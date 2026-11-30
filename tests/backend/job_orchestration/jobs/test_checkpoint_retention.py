"""The checkpoint retention of the batch profile (EPIC-066 Lote 3, decision 4)."""

import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import batch_profile
from dsgeorref.contexts.job_orchestration.domain.jobs.batch import BatchProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError


def test_the_profile_keeps_checkpoints_for_seven_days():
    assert batch_profile() == BatchProfile(8, 7 * 86400)


@pytest.mark.parametrize("retention", (0, -1, 366 * 86400 + 1, 1.5, "604800", True))
def test_an_unusable_retention_is_refused(retention):
    with pytest.raises(JobError):
        BatchProfile(8, retention)


def test_a_profile_without_the_retention_is_refused():
    with pytest.raises(JobError):
        BatchProfile.load({"window": {"items_in_flight": 8}})
