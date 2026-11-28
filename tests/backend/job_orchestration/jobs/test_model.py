"""STORY-0068: the domain, the contract and the database agree on states (REQ-DBSCHEMA-008)."""

import json
import uuid
from pathlib import Path

import pytest
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    JOB_TRANSITIONS,
    UNIT_TRANSITIONS,
    JobError,
    Plan,
    UnitSpec,
    outcome,
    progress,
    task_envelope,
    transition,
)
from jsonschema import Draft202012Validator

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = json.loads(
    (
        ROOT
        / "contracts/contexts/job_orchestration/job"
        / "modelo-de-job-e-maquina-de-estados-no-postgresql/state-machine.json"
    ).read_text(encoding="utf-8")
)
VERSIONS = (
    ROOT / "src/backend/dsgeorref/contexts/job_orchestration/adapters/jobs/migrations/versions"
)
# The transition rows of every schema version (v4 added the blocked unit state, EPIC-018).
SQL = "\n".join(path.read_text(encoding="utf-8") for path in sorted(VERSIONS.glob("jobs_v*.sql")))
ENVELOPE = json.loads((ROOT / "contracts/events/task-envelope.schema.json").read_text("utf-8"))
OPENAPI = (ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8")


def as_sets(table):
    return {state: set(targets) for state, targets in table.items()}


def test_contract_domain_and_database_share_the_transitions():
    assert as_sets(JOB_TRANSITIONS) == as_sets(CONTRACT["job"]["transitions"])
    assert as_sets(UNIT_TRANSITIONS) == as_sets(CONTRACT["work_unit"]["transitions"])
    for source, targets in JOB_TRANSITIONS.items():
        for target in targets:
            assert f"('{source}','{target}')" in SQL, (source, target)
    for source, targets in UNIT_TRANSITIONS.items():
        for target in targets:
            assert f"('{source}','{target}')" in SQL, (source, target)
    # OpenAPI Job.state is the same closed set.
    states = CONTRACT["job"]["states"]
    block = OPENAPI[OPENAPI.index("    Job:\n") :]
    block = block[: block.index("progress:")]
    assert all(f"- {state}" in block for state in states)


def test_terminal_states_have_no_exit_except_resume():
    for state in CONTRACT["job"]["terminal"]:
        assert JOB_TRANSITIONS[state] <= {"queued"}
    with pytest.raises(JobError):
        transition(JOB_TRANSITIONS, "succeeded", "running")
    with pytest.raises(JobError):
        transition(UNIT_TRANSITIONS, "quarantined", "pending")


@pytest.mark.parametrize(
    ("states", "cancel", "expected"),
    (
        (["succeeded", "succeeded"], False, "succeeded"),
        (["succeeded", "failed"], False, "partial"),
        (["failed", "quarantined"], False, "failed"),
        (["cancelled", "cancelled"], True, "cancelled"),
        (["succeeded", "cancelled"], True, "partial"),
        (["succeeded", "running"], False, None),
        (["pending"], True, None),
        ([], False, None),
    ),
)
def test_outcome(states, cancel, expected):
    assert outcome(states, cancel) == expected


def test_progress_counts_finished_units():
    assert progress([]) == 0.0
    # One unit per item: a unit is done once it is no longer pending or running.
    flat = [("succeeded", ["succeeded"]), ("pending", ["pending"]), ("failed", ["failed"])]
    assert progress([*flat, ("running", ["running"])]) == 0.5
    assert progress([("succeeded", ["succeeded"])]) == 1.0


def test_progress_counts_the_stages_an_ended_item_will_not_run():
    # An item that failed at its first stage will not run its two blocked stages.
    failed = ("failed", ["failed", "blocked", "blocked"])
    # An open item: one stage done, the next running, the last still blocked.
    open_item = ("running", ["succeeded", "running", "blocked"])
    assert progress([failed, open_item]) == round(4 / 6, 6)


def test_req_worker_001_envelope_is_minimal_and_versioned():
    ids = {name: uuid.uuid4() for name in ("task_id", "job_id", "work_unit_id", "attempt_id")}
    envelope = task_envelope(
        **ids,
        kind="classic.match",
        payload_ref="plan://p/unit/0",
        idempotency_key="attempt-key-0000000001",
        resource_class="standard",
    )
    Draft202012Validator(ENVELOPE).validate(envelope)
    assert set(envelope) <= set(ENVELOPE["properties"])
    # Only identifiers and technical context: no inputs, paths or credentials inlined.
    assert all(isinstance(value, str) for value in envelope.values())
    with pytest.raises(JobError):
        task_envelope(
            **ids, kind="k", payload_ref="r", idempotency_key="short", resource_class="standard"
        )
    with pytest.raises(JobError):
        task_envelope(
            **ids, kind="k", payload_ref="r", idempotency_key="x" * 16, resource_class="huge"
        )


def test_plans_and_units_are_validated():
    with pytest.raises(JobError):
        UnitSpec("", "ref", "standard")
    with pytest.raises(JobError):
        UnitSpec("kind", "ref", "quantum")
    with pytest.raises(JobError):
        Plan(uuid.uuid4(), "1.0.0", ())
