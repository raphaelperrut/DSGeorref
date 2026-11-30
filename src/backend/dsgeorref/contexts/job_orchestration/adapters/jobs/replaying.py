"""The profiles an offline simulation of this version replays with (EPIC-104 Lote 2)."""

from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import RetryPolicy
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
