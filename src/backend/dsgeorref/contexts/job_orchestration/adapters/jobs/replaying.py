"""Offline replay of scheduler snapshots (EPIC-104 Lotes 2 and 3).

`replay_library` holds the profiles of this version. `replay_file` reads a file with
`snapshots` (scheduler-snapshot/1) and the `profiles` they name (`{"kind": "resource" |
"retry", "document": ...}`, as the scheduler bundle carries them) and returns the
scheduler-replay/1 report. It opens no database, broker or worker. `dsgeorref ops replay`
runs it.
"""

import json
from pathlib import Path
from typing import Any

from dsgeorref.contexts.job_orchestration.domain.jobs.divergence import report
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, RetryPolicy
from dsgeorref.contexts.job_orchestration.domain.jobs.replay import Library
from dsgeorref.contexts.job_orchestration.domain.jobs.scheduling import profile_ref

from .runtime import contract_document, resource_document


def replay_library() -> Library:
    """The repository's resource profile and retry policy, by the digests snapshots name."""
    document, contract = resource_document(), contract_document()
    retry = {"version": contract["version"], "retry": contract["retry"]}
    return Library(
        (
            (profile_ref(document), ResourceProfile.load(document)),
            (profile_ref(retry), RetryPolicy.load(contract["retry"])),
        )
    )


def replay_file(bundle: Path, profile: Path | None = None) -> tuple[dict[str, Any], int]:
    """The report and the exit code: 0 when every decision is equivalent, 3 otherwise.
    ValueError for a file that cannot be read as snapshots and profiles."""
    try:
        document = json.loads(bundle.read_text(encoding="utf-8"))
        snapshots = document["snapshots"]
        if not isinstance(snapshots, list):
            raise ValueError("snapshots")
        library = replay_library()
        for entry in document.get("profiles", []):
            _add(library, entry)
        instead, what_if = None, None
        if profile is not None:
            chosen = json.loads(profile.read_text(encoding="utf-8"))
            instead, what_if = ResourceProfile.load(chosen), profile_ref(chosen)
    except (OSError, KeyError, TypeError, AttributeError, JobError) as error:
        raise ValueError("unreadable replay input") from error
    result = report(snapshots, library, instead, what_if)
    return result, 0 if result["counts"]["equivalent"] == result["decisions"] else 3


def _add(library: Library, entry: Any) -> None:
    kind, document = entry["kind"], entry["document"]
    if kind == "resource":
        library.add(profile_ref(document), ResourceProfile.load(document))
    elif kind == "retry":
        library.add(profile_ref(document), RetryPolicy.load(document["retry"]))
    else:
        raise KeyError(kind)
