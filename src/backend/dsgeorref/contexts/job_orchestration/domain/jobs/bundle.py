"""The scheduler bundle (EPIC-104 Lote 4, REQ-SRP-004): a job's decisions, redacted.

`assemble` builds `scheduler-bundle/1` from a job and its scheduler snapshots, ready to be
replayed offline (`dsgeorref ops replay`) with the profiles it carries. Redaction is an
allowlist: the snapshots carry no payload or result reference, actor or secret already;
here every identifier of another job, its stages and another project is replaced by a
pseudonym, the same one everywhere in the bundle, so the decisions still compute again.
Pseudonyms come from an HMAC under a salt drawn for this bundle and never kept, so they
cannot be traced back. The bundle carries no raster payload, never more than
MAX_SNAPSHOTS snapshots, and the SHA-256 of its canonical JSON; signing it is ADR-061.
"""

import copy
import hashlib
import hmac
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

SCHEMA = "scheduler-bundle/1"
MAX_SNAPSHOTS = 20000
Record = dict[str, Any]
Alias = Callable[[str], str]


def canonical(document: Mapping[str, Any]) -> bytes:
    """Sorted keys, no spaces, ASCII: what the SHA-256 and the signature cover."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def pseudonym(salt: bytes) -> Alias:
    def alias(value: str) -> str:
        digest = hmac.new(salt, value.encode(), hashlib.sha256).hexdigest()
        return f"anon-{digest[:32]}"

    return alias


def assemble(
    job: Mapping[str, Any],
    snapshots: Sequence[Mapping[str, Any]],
    profiles: Sequence[Record],
    alias: Alias,
    now: datetime,
) -> Record:
    """The bundle without its signature: job, redacted snapshots, profiles, integrity."""
    kept = list(snapshots[:MAX_SNAPSHOTS])
    own = {"jobId": str(job["id"]), "projectId": str(job["project_id"])}
    document: Record = {
        "schema": SCHEMA,
        "generatedAt": now.isoformat(),
        "job": {
            **own,
            "state": job["state"],
            "planVersion": job.get("plan_version"),
            "executionMode": job.get("execution_mode"),
            "createdAt": job["created_at"].isoformat(),
        },
        "redaction": {
            "rule": "allowlist",
            "pseudonymized": ["the jobs, stages and projects of other jobs"],
            "absent": [
                "payload references",
                "result references",
                "actors",
                "secrets",
                "raster payloads",
            ],
        },
        "limits": {
            "maxSnapshots": MAX_SNAPSHOTS,
            "truncated": len(snapshots) > MAX_SNAPSHOTS,
        },
        "snapshots": [redact(snapshot, own, alias) for snapshot in kept],
        "profiles": list(profiles),
    }
    document["integrity"] = {"algorithm": "SHA-256", "digest": digest(document)}
    return document


def digest(document: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical bundle without `integrity` and `signature`."""
    body = {k: v for k, v in document.items() if k not in ("integrity", "signature")}
    return hashlib.sha256(canonical(body)).hexdigest()


def redact(snapshot: Mapping[str, Any], own: Mapping[str, str], alias: Alias) -> Record:
    """A copy whose candidate and waiting stages keep only this job's identifiers."""
    copied: Record = copy.deepcopy(dict(snapshot))
    given = copied.get("input")
    if isinstance(given, dict):
        if isinstance(given.get("candidate"), dict):
            _entry(given["candidate"], own, alias)
        view = given.get("view")
        if isinstance(view, dict):
            for entry in view.get("waiting", []):
                _entry(entry, own, alias)
    return copied


def _entry(entry: Record, own: Mapping[str, str], alias: Alias) -> None:
    ours = entry.get("jobId") == own["jobId"]
    if not ours:
        entry["jobId"] = alias(str(entry.get("jobId")))
        entry["unitId"] = alias(str(entry.get("unitId")))
    if entry.get("projectId") != own["projectId"]:
        entry["projectId"] = alias(str(entry.get("projectId")))
