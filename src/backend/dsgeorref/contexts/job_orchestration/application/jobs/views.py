"""Transport views of BC-010 jobs (OpenAPI shapes), shared by the REST adapter and the CLI."""

from typing import Any

Record = dict[str, Any]


def event_view(row: Record) -> dict[str, Any]:
    """OpenAPI `JobEvent`."""
    return {
        "eventId": str(row["id"]),
        "jobId": str(row["job_id"]),
        "sequence": row["sequence"],
        "type": row["type"],
        "occurredAt": row["occurred_at"].isoformat(),
        "payload": row["payload"],
    }


def job_view(row: Record) -> dict[str, Any]:
    """OpenAPI 2.6.0 `Job`."""
    return {
        "jobId": str(row["id"]),
        "projectId": str(row["project_id"]),
        "planId": str(row["plan_id"]),
        "state": row["state"],
        "progress": float(row["progress"]),
        "revision": row["revision"],
        "createdAt": row["created_at"].isoformat(),
        "updatedAt": row["updated_at"].isoformat(),
        "paused": bool(row.get("paused", False)),
        "priority": row.get("priority", "normal"),
    }


def item_view(row: Record) -> dict[str, Any]:
    """OpenAPI 2.10.0 `JobItem`: one image of the batch and its verdict (EPIC-018); waitReason
    is why its next stage waits for the Resource Governor, if it does (EPIC-019)."""
    return {
        "itemId": str(row["id"]),
        "key": row["key"],
        "position": row["position"],
        "state": row["state"],
        "admitted": row["admitted_at"] is not None,
        "cancelRequested": row["cancel_requested_at"] is not None,
        "paused": row.get("paused_at") is not None,
        "failureCode": row["failure_code"],
        "resultRef": row["result_ref"],
        "stages": int(row["stages"]),
        "stagesSucceeded": int(row["stages_succeeded"]),
        "waitReason": row.get("wait_reason"),
        "updatedAt": row["updated_at"].isoformat(),
    }


def accepted(row: Record, command: str) -> dict[str, Any]:
    """OpenAPI `AcceptedOperation`: the job is the operation; the image, for the item
    commands (cancel_item, pause_item, resume_item)."""
    if command in {"cancel", "cancel_item"}:
        state = "cancelled" if row["state"] == "cancelled" else "accepted"
        submitted = row["cancel_requested_at"]
    elif command == "priority":
        state, submitted = "accepted", row["updated_at"]
    elif command in {"pause", "pause_item"}:
        state, submitted = "accepted", row["paused_at"] or row["updated_at"]
    else:
        state, submitted = "accepted", row["updated_at"]
    return {"operationId": str(row["id"]), "state": state, "submittedAt": submitted.isoformat()}


def _instant(value: Any) -> str | None:
    return None if value is None else value.isoformat()


def quota_view(row: Record) -> Record:
    """OpenAPI 2.12.0 `ProjectQuota` (EPIC-068): the limits and their latest changes."""
    return {
        "projectId": str(row["project_id"]),
        "share": row["share"],
        "maxStages": row["max_stages"],
        "globalShare": row["global_share"],
        "revision": row["revision"],
        "updatedAt": _instant(row["updated_at"]),
        "changes": [
            {
                "revision": change["revision"],
                "shareFrom": None if change["share_from"] is None else float(change["share_from"]),
                "shareTo": None if change["share_to"] is None else float(change["share_to"]),
                "maxStagesFrom": change["max_stages_from"],
                "maxStagesTo": change["max_stages_to"],
                "actor": str(change["actor"]),
                "changedAt": change["changed_at"].isoformat(),
            }
            for change in row["changes"]
        ],
    }


def attempt_view(row: Record) -> Record:
    """OpenAPI 2.18.0 `JobAttempt` (EPIC-069, EPIC-066): one acquisition of a stage, on the
    timeline, with its latest checkpoint decision."""
    finished = row["finished_at"]
    duration = None if finished is None else (finished - row["started_at"]).total_seconds()
    return {
        "attemptId": str(row["id"]),
        "unitId": str(row["work_unit_id"]),
        "itemKey": row.get("item_key"),
        "stage": row.get("stage"),
        "kind": row["kind"],
        "resourceClass": row["resource_class"],
        "number": row["number"],
        "state": row["state"],
        "priority": row.get("priority"),
        "failureCode": row["failure_code"],
        "startedAt": row["started_at"].isoformat(),
        "finishedAt": _instant(finished),
        "durationSeconds": None if duration is None else round(duration, 3),
        "gpuDevice": row.get("gpu_device"),
        "fallback": row.get("fallback"),
        "checkpoint": _checkpoint_decision(row),
    }


def _checkpoint_decision(row: Record) -> Record | None:
    """OpenAPI 2.18.0 `CheckpointDecision` (EPIC-066): the attempt's latest restore, or None
    when it never asked for a checkpoint."""
    if row.get("checkpoint_outcome") is None:
        return None
    checkpoint = row["checkpoint_id"]
    return {
        "outcome": row["checkpoint_outcome"],
        "checkpointId": None if checkpoint is None else str(checkpoint),
        "mismatch": list(row["checkpoint_mismatch"]),
        "decidedAt": row["checkpoint_decided_at"].isoformat(),
    }
