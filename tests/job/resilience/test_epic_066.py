"""The canonical tests of EPIC-066 (#230) over real Celery workers and RabbitMQ.

They read the epic end to end: a worker dies after its checkpoint commit, and the retry
reuses the checkpoint only when it declares the same manifest and its content is intact;
every restore leaves its decision, every checkpoint is released once with its job event,
and the reconcile checks pass. The scale test runs 300 stages that checkpoint every step.

Runs only where a broker exists (CI sets FOUNDATION_BROKER_URL).
"""

import importlib.util
import time

import pytest
from conftest import ROOT, sql

spec = importlib.util.spec_from_file_location(
    "epic016_resilience_for_066", ROOT / "tests/job/resilience/test_resilience.py"
)
resilience = importlib.util.module_from_spec(spec)
spec.loader.exec_module(resilience)
broker, workers, supervisor = resilience.broker, resilience.workers, resilience.supervisor
create, units, reconciled = resilience.create, resilience.units, resilience.reconciled
pytestmark = resilience.pytestmark


def decisions(dsn, unit_id):
    """(attempt number, outcome, mismatch) of every restore of the unit, in order."""
    return [
        (number, outcome, list(mismatch))
        for number, outcome, mismatch in sql(
            dsn,
            "SELECT a.number, d.outcome, d.mismatch FROM jobs.checkpoint_decisions d "
            "JOIN jobs.attempts a ON a.id = d.attempt_id WHERE d.work_unit_id = %s "
            "ORDER BY d.decided_at, d.id",
            (unit_id,),
        )
    ]


def released(dsn, unit_id):
    """(ref, reason, the job event agrees) of every released checkpoint of the unit."""
    return sql(
        dsn,
        "SELECT c.ref, r.reason, EXISTS (SELECT 1 FROM jobs.job_events e "
        "WHERE e.type = 'CheckpointReleased' AND e.payload->>'checkpointId' = c.id::text "
        "AND e.payload->>'reason' = r.reason AND e.payload->>'ref' = c.ref) "
        "FROM jobs.checkpoint_releases r JOIN jobs.checkpoints c ON c.id = r.checkpoint_id "
        "WHERE c.work_unit_id = %s ORDER BY c.created_at, c.id",
        (unit_id,),
    )


def run_one(service, supervisor, workers, kind):
    _jobs, _plans, dsn = service
    workers.start("w1")
    job_id = create(service, kind)
    supervisor.settle([job_id])
    supervisor.tick()  # the recover beat releases what the closed unit no longer needs
    ((unit_id, state, count, _code, result),) = units(dsn, job_id)
    assert (state, count, result) == ("succeeded", 2, f"artifacts://{unit_id}")
    return dsn, unit_id


def test_epic_066_canonico_a_verified_checkpoint_is_reused_then_released(
    service, supervisor, workers
):
    dsn, unit_id = run_one(service, supervisor, workers, "test.checkpoint")
    ref = f"checkpoints://{unit_id}/half"
    assert [line[3] for line in workers.runs(unit_id)] == ["-", ref]  # the retry resumed
    assert decisions(dsn, unit_id) == [(1, "none", []), (2, "reused", [])]
    assert released(dsn, unit_id) == [(ref, "unit_closed", True)]
    reconciled(dsn)


def test_epic_066_canonico_new_code_starts_from_scratch(service, supervisor, workers):
    dsn, unit_id = run_one(service, supervisor, workers, "test.upgraded")
    assert [line[3] for line in workers.runs(unit_id)] == ["-", "-"]
    assert decisions(dsn, unit_id) == [(1, "none", []), (2, "incompatible", ["codeVersion"])]
    assert released(dsn, unit_id) == [(f"checkpoints://{unit_id}/half", "unit_closed", True)]
    reconciled(dsn)


def test_epic_066_canonico_changed_content_is_never_reused(service, supervisor, workers):
    dsn, unit_id = run_one(service, supervisor, workers, "test.tampered")
    assert [line[3] for line in workers.runs(unit_id)] == ["-", "-"]
    assert decisions(dsn, unit_id) == [(1, "none", []), (2, "digest_mismatch", [])]
    assert released(dsn, unit_id) == [(f"checkpoints://{unit_id}/half", "unit_closed", True)]
    reconciled(dsn)


STAGES = 300


@pytest.mark.scale
def test_epic_066_escala_300_stages_checkpoint_every_step(service, supervisor, workers):
    """300 stages x 3 checkpoints over two workers; a quarter fail once after step 1."""
    _jobs, _plans, dsn = service
    workers.start("w1", concurrency=2)
    workers.start("w2", concurrency=2)
    job_ids = [create(service, *["test.staged"] * 30) for _ in range(STAGES // 30)]
    supervisor.settle(job_ids, seconds=600)
    assert set(resilience.jobs_states(dsn, job_ids)) == {"succeeded"}
    # The last beat finishes what the beats during the run left; each pass is bounded.
    passes, started = [], time.monotonic()
    while (count := supervisor.engine.release_checkpoints(100)) > 0:
        passes.append(count)
    elapsed = time.monotonic() - started
    assert len(passes) <= 3 and elapsed < 30, (passes, elapsed)
    stages = sql(
        dsn,
        "SELECT u.id, u.attempts, (SELECT count(*) FROM jobs.checkpoints c "
        "WHERE c.work_unit_id = u.id) FROM jobs.work_units u WHERE u.job_id = ANY(%s)",
        (job_ids,),
    )
    assert len(stages) == STAGES
    assert {checkpoints for _id, _attempts, checkpoints in stages} == {3}
    retried = [unit_id for unit_id, attempts, _ in stages if attempts == 2]
    assert retried and {attempts for _id, attempts, _ in stages} == {1, 2}
    for unit_id in retried:  # the retry resumed from step 1, verified
        assert decisions(dsn, unit_id) == [(1, "none", []), (2, "reused", [])]
        # Two workers' logs are read file by file, not in time order.
        notes = sorted(line[3] for line in workers.runs(unit_id))
        assert notes == ["-", f"checkpoints://{unit_id}/1"]
    # Every checkpoint released once, with its event: two superseded, the last at the close.
    reasons = sql(
        dsn,
        "SELECT r.reason, count(*) FROM jobs.checkpoint_releases r "
        "JOIN jobs.checkpoints c ON c.id = r.checkpoint_id "
        "JOIN jobs.work_units u ON u.id = c.work_unit_id WHERE u.job_id = ANY(%s) GROUP BY 1",
        (job_ids,),
    )
    assert dict(reasons) == {"superseded": 2 * STAGES, "unit_closed": STAGES}
    assert sql(
        dsn,
        "SELECT count(*) FROM jobs.job_events WHERE type = 'CheckpointReleased' "
        "AND job_id = ANY(%s)",
        (job_ids,),
    ) == [(3 * STAGES,)]
    reconciled(dsn)
