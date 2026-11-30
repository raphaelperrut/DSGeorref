"""EPIC-104 Lote 2 (REQ-SRP-002): recorded scheduler decisions are simulated offline.

The simulation reads a scheduler snapshot alone and computes the decision again: it needs
no database, broker, worker, provider or image. The conftest replays every snapshot each
test of this folder records; these tests pin the canonical evidence and the edges.
"""

import copy
import subprocess
import sys
import uuid

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.replaying import replay_library
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.application.jobs.governor import Governor
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from dsgeorref.contexts.job_orchestration.domain.jobs.replay import Library, simulate

ACTOR = uuid.uuid4()


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else []


def ready_now(dsn):
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() - interval '1 second', "
        "revision = revision + 1 WHERE state = 'pending'",
    )


def snapshots(dsn):
    rows = "SELECT snapshot FROM jobs.scheduler_decisions ORDER BY decided_at, id"
    return [snapshot for (snapshot,) in sql(dsn, rows)]


def recorded_history(service, engine):
    """A deferral, admissions, a transient failure, a lost lease and a permanent failure."""
    jobs, plans, dsn = service
    project = uuid.uuid4()
    jobs.create(ACTOR, project, f"replay-{uuid.uuid4().hex}", plans.add(project, units=2), "direct")
    blind = build_engine(dsn, "blind", governor=Governor(resource_profile(), lambda: None))
    assert blind.acquire() is None  # capacity_unknown
    ready_now(dsn)
    first = engine.acquire()
    engine.fail(first, "transient", "io_timeout")
    ready_now(dsn)
    engine.acquire()
    sql(
        dsn,
        "UPDATE jobs.work_units SET lease_expires_at = now() - interval '1 second', "
        "revision = revision + 1 WHERE state = 'running'",
    )
    engine.recover()
    ready_now(dsn)
    for lease in iter(engine.acquire, None):
        engine.fail(lease, "permanent", "bad_input")
    return dsn


def test_offline_scheduler_decision_replay_without_scientific_workload_or_providers(
    service, engine
):
    """REQ-SRP-002 canonical evidence."""
    dsn = recorded_history(service, engine)
    recorded = snapshots(dsn)
    outcomes = {(s["kind"], s["outcome"].get("reason", s["outcome"].get("target")))
                for s in recorded}  # fmt: skip
    assert {
        ("deferral", "capacity_unknown"),
        ("admission", None),
        ("retry", "pending"),
        ("retry", "failed"),
    } <= outcomes
    assert any(s["kind"] == "retry" and s["input"]["failureClass"] == "lease_expired"
               for s in recorded)  # fmt: skip
    library = replay_library()
    results = [simulate(snapshot, library) for snapshot in recorded]
    resolved = [r for r in results if r.agrees is not None]
    assert resolved and all(r.agrees for r in resolved)
    # Only the two stages the governor without the repository's profile deferred are
    # unresolved: their snapshots name no profile digest.
    unresolved = [s for s, r in zip(recorded, results, strict=True) if r.agrees is None]
    assert [(s["kind"], s["profiles"]["resource"]["digest"]) for s in unresolved] == [
        ("deferral", None),
        ("deferral", None),
    ]


def test_the_simulation_loads_no_database_broker_adapter_or_handler():
    probe = (
        "import sys; import dsgeorref.contexts.job_orchestration.domain.jobs.replay; "
        "bad = ('psycopg', 'celery', 'kombu', 'sqlalchemy', 'alembic', "
        "'dsgeorref.contexts.job_orchestration.adapters', "
        "'dsgeorref.contexts.job_orchestration.application'); "
        "print(sorted(m for m in sys.modules if m.startswith(bad)))"
    )
    found = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert found == "[]"


@pytest.fixture
def history(service, engine):
    dsn = recorded_history(service, engine)
    return snapshots(dsn)


def first(history, kind, **outcome):
    return copy.deepcopy(
        next(
            s for s in history
            if s["kind"] == kind and all(s["outcome"].get(k) == v for k, v in outcome.items())
        )
    )  # fmt: skip


def test_a_changed_admission_outcome_disagrees(history):
    snapshot = first(history, "admission")
    snapshot["outcome"]["reason"] = "memory"
    result = simulate(snapshot, replay_library())
    assert result.agrees is False and result.computed["reason"] is None


def test_changed_inputs_lead_to_another_decision(history):
    snapshot = first(history, "admission")
    snapshot["input"]["capacity"] = None  # had there been no snapshot of the machine
    result = simulate(snapshot, replay_library())
    assert (result.agrees, result.computed["reason"]) == (False, "capacity_unknown")


@pytest.mark.parametrize(
    ("change", "agrees"),
    (
        ({}, True),
        ({"target": "failed"}, False),
        ({"delaySeconds": 10_000}, False),
        ({"delaySeconds": 0}, False),
    ),
)
def test_a_retry_agrees_on_the_target_and_a_delay_in_range(history, change, agrees):
    snapshot = first(history, "retry", target="pending")
    snapshot["outcome"].update(change)
    result = simulate(snapshot, replay_library())
    low, high = result.computed["delayRange"]
    assert 1 <= low <= high and result.agrees is agrees


def test_a_profile_missing_from_the_library_is_unresolved(history):
    result = simulate(first(history, "admission"), Library())
    assert (result.agrees, result.computed) == (None, None)


@pytest.mark.parametrize(
    "broken",
    (
        lambda s: s.update(schema="scheduler-snapshot/0"),
        lambda s: s.update(kind="guess"),
        lambda s: s["input"].pop("view"),
        lambda s: s["input"].update(capacity={"recordedAt": "yesterday"}),
        lambda s: s.update(outcome=None),
    ),
)
def test_a_malformed_snapshot_is_refused(history, broken):
    snapshot = first(history, "admission")
    broken(snapshot)
    with pytest.raises(JobError):
        simulate(snapshot, replay_library())
