"""EPIC-104 Lote 2 (REQ-SRP-002): recorded scheduler decisions are simulated offline.

The simulation reads a scheduler snapshot alone and computes the decision again: it needs
no database, broker, worker, provider or image. The conftest replays every snapshot each
test of this folder records; these tests pin the canonical evidence and the edges.
"""

import copy
import json
import subprocess
import sys
import uuid

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.replaying import replay_library
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    resource_document,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.application.jobs.governor import Governor
from dsgeorref.contexts.job_orchestration.domain.jobs.divergence import report
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from dsgeorref.contexts.job_orchestration.domain.jobs.replay import Library, simulate
from dsgeorref.contexts.job_orchestration.domain.jobs.scheduling import profile_ref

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
    engine.fail(first, "transient", "stage_timeout")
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


# Lote 3 (REQ-SRP-003): the replay report classifies divergences ---------------------------


def tighter_profile():
    """The repository profile where a standard stage needs more memory than the machine."""
    document = copy.deepcopy(resource_document())
    document["classes"]["standard"]["memory_bytes"] = 10**15
    return document


def test_invariant_equivalence_divergence_classification_and_first_causal_event(history):
    """REQ-SRP-003 canonical evidence."""
    library = replay_library()
    named = [s for s in history if s["profiles"].get("resource", {"digest": 1})["digest"]]
    clean = report(named, library)
    assert clean["counts"] == {"equivalent": len(named), "code_change": 0,
                               "profile_change": 0, "incomplete_snapshot": 0}  # fmt: skip
    assert (clean["firstDivergence"], clean["scope"], clean["scientificResults"]) == (
        None, "operational", "not_compared",
    )  # fmt: skip
    # Two recorded outcomes no longer match their inputs; the input is out of time order.
    tampered = copy.deepcopy(named)
    admitted = [i for i, s in enumerate(tampered) if s["kind"] == "admission"]
    retried = [i for i, s in enumerate(tampered) if s["kind"] == "retry"]
    tampered[admitted[0]]["outcome"]["reason"] = "memory"
    tampered[retried[-1]]["outcome"]["target"] = "quarantined"
    shuffled = list(reversed(tampered))
    found = report(shuffled, library)
    assert found["counts"]["code_change"] == 2 and found["decisions"] == len(named)
    first = found["firstDivergence"]
    assert first["classification"] == "code_change"
    assert first["decidedAt"] == tampered[admitted[0]]["decidedAt"]  # earliest, not first read
    assert first["index"] == len(named) - 1 - admitted[0]
    assert (first["recorded"]["reason"], first["computed"]["reason"]) == ("memory", None)
    assert [d["decidedAt"] for d in found["divergences"]] == sorted(
        d["decidedAt"] for d in found["divergences"]
    )


def test_another_profile_is_a_profile_change_not_a_code_change(history):
    document = tighter_profile()
    found = report(history, replay_library(), ResourceProfile.load(document),
                   profile_ref(document))  # fmt: skip
    assert found["whatIf"] == profile_ref(document)
    changed = [d for d in found["divergences"] if d["classification"] == "profile_change"]
    # Admissions would have waited for memory; the deferrals still wait for a snapshot of
    # the machine, but for a larger stage.
    assert {(d["kind"], d["computed"]["reason"]) for d in changed} == {
        ("admission", "memory"),
        ("deferral", "capacity_unknown"),
    }
    assert all(d["computed"]["need"]["memory_bytes"] == 10**15 for d in changed)
    assert found["counts"]["code_change"] == 0  # retries still agree with their policy


def test_what_cannot_be_computed_again_is_an_incomplete_snapshot(history):
    valid = first(history, "admission")
    broken = copy.deepcopy(valid)
    broken["input"].pop("view")
    found = report([valid, broken, "not a snapshot"], replay_library())
    assert found["counts"] == {"equivalent": 1, "code_change": 0, "profile_change": 0,
                               "incomplete_snapshot": 2}  # fmt: skip
    # The unreadable entry comes first in time order; neither has an outcome to compare.
    assert [(d["index"], d["recorded"]) for d in found["divergences"]] == [
        (2, None),
        (1, None),
    ]
    unknown = report([valid], Library())  # its profile is not known here
    assert unknown["firstDivergence"]["classification"] == "incomplete_snapshot"
    assert unknown["firstDivergence"]["recorded"] == valid["outcome"]


def test_the_report_never_reads_results(history):
    text = json.dumps(report(history, replay_library()))
    assert "artifacts://" not in text and "result" not in text.replace("Results", "")
