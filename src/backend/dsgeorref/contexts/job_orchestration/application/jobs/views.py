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
