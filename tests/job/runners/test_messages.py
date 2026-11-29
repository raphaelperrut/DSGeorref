"""REQ-EPIC-015: a task message carries identifiers and version only."""

import uuid

import pytest
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    JobError,
    check_envelope,
    task_envelope,
)


def envelope(**changes):
    base = task_envelope(
        task_id=uuid.uuid4(),
        job_id=uuid.uuid4(),
        work_unit_id=uuid.uuid4(),
        attempt_id=uuid.uuid4(),
        kind="classic.match",
        payload_ref="plan://p/unit/0",
        idempotency_key="unit-key-0000000001",
        resource_class="standard",
    )
    base["not_before"] = "2026-11-22T12:00:00+00:00"
    return {**base, **changes}


def test_valid_envelope_passes_unchanged():
    message = envelope()
    assert check_envelope(message) == message


@pytest.mark.parametrize(
    "message",
    (
        envelope(extra="field"),
        {k: v for k, v in envelope().items() if k != "job_id"},
        envelope(job_id="not-a-uuid"),
        envelope(schema_version="2.0.0"),
        envelope(resource_class="quantum"),
        envelope(idempotency_key="short"),
        envelope(kind=""),
        envelope(payload_ref="/var/lib/dsgeorref/objects/aa/bb/x"),
        envelope(payload_ref="C:\\Users\\scene.tif"),
        envelope(payload_ref="file:///etc/passwd"),
        envelope(payload_ref="~/scene.tif"),
        envelope(payload_ref="plan://" + "x" * 270_000),
        envelope(payload_ref="bin\x00ary"),
        envelope(attempts=3),
        "not a mapping",
        None,
    ),
)
def test_anything_else_is_rejected(message):
    with pytest.raises(JobError) as error:
        check_envelope(message)
    assert error.value.code == "invalid_input"


def test_non_text_values_are_rejected():
    with pytest.raises(JobError):
        check_envelope({**envelope(), "kind": 7})
