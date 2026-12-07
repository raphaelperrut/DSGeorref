"""STORY-0085 (#197): the `reconcile` command checks the cross-row job invariants.

It reads one snapshot, changes nothing, prints JSON and exits 1 on any violation. Each
corruption below is written with the row guards off (session_replication_role =
replica), the way a faulty backfill or manual repair could leave the data.
"""

import json

import psycopg
import pytest
from conftest import ACTOR, PROJECT, key, ready_now, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.invariants import CHECKS
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import CONTRACT
from dsgeorref.contexts.job_orchestration.adapters.messaging import commands

V1 = {"format": "unit-state/1", "codeVersion": "1.0.0", "inputs": {}, "schemas": {}}
CONTENT = "c" * 64  # the content digest these checkpoints declare


def reconcile(dsn, capsys):
    code = commands.main(["reconcile"], {"DSGEOREF_JOBS_DSN": dsn})
    return code, json.loads(capsys.readouterr().out)


def unguarded(dsn, statement):
    with psycopg.connect(dsn) as connection:
        connection.execute("SET session_replication_role = replica")
        connection.execute(statement)


@pytest.fixture
def history(service, engine):
    """Every path of Lote 1: success with result, retry, failure, cancellation, checkpoint."""
    jobs, plans, dsn = service
    done = jobs.create(ACTOR, PROJECT, key("done"), plans.add(PROJECT, units=2), "direct")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://a/1", CONTENT)
    assert engine.checkpoint(lease, {**V1, "codeVersion": "2.0.0"}) is None  # incompatible
    engine.succeed(lease, "artifacts://a")
    engine.fail(engine.acquire(), "transient", "stage_timeout")
    ready_now(dsn)
    engine.fail(engine.acquire(), "permanent", "bad_input")
    cancelled = jobs.create(ACTOR, PROJECT, key("cancel"), plans.add(PROJECT, units=1), "direct")
    jobs.request_cancel(ACTOR, cancelled["id"], key("cancel"))
    jobs.create(ACTOR, PROJECT, key("busy"), plans.add(PROJECT, units=1), "direct")
    busy = engine.acquire()  # left running under its lease
    assert engine.checkpoint(busy, V1) is None  # nothing to reuse: none
    return jobs, plans, done, dsn


def test_contract_lists_every_check():
    document = json.loads(CONTRACT.read_text(encoding="utf-8"))
    assert document["version"] == "1.17.0"
    assert set(document["reconcile"]["checks"]) == set(CHECKS)


def test_epic_016_superficie_consistent_history_passes(history, capsys):
    _jobs, _plans, done, dsn = history
    assert sql(dsn, "SELECT state FROM jobs.jobs WHERE id = %s", (done["id"],)) == [("partial",)]
    rows = "SELECT (SELECT count(*) FROM jobs.job_events), (SELECT count(*) FROM jobs.outbox)"
    before = sql(dsn, rows)
    code, report = reconcile(dsn, capsys)
    assert code == 0 and report["ok"] is True
    assert set(report["checks"]) == set(CHECKS)
    assert all(c == {"violations": 0, "sample": []} for c in report["checks"].values())
    assert sql(dsn, rows) == before  # read only: no event, no outbox row


RUNNING = "(SELECT id FROM jobs.work_units WHERE state = 'running')"

CORRUPTIONS = {
    "lease_without_attempt": "UPDATE jobs.attempts SET state = 'expired', finished_at = now() "
    "WHERE state = 'running'",
    "attempt_without_lease": "UPDATE jobs.work_units SET state = 'pending', lease_owner = NULL, "
    "lease_expires_at = NULL WHERE state = 'running'",
    "attempt_count": f"UPDATE jobs.work_units SET attempts = attempts + 1 WHERE id = {RUNNING}",
    "spec_drift": f"UPDATE jobs.attempts SET spec_digest = '{'0' * 64}' WHERE state = 'running'",
    "checkpoint_binding": f"UPDATE jobs.checkpoints SET spec_digest = '{'a' * 64}'",
    # A decision without a checkpoint moved to another unit: only its attempt gives it away.
    "checkpoint_decision_binding": "UPDATE jobs.checkpoint_decisions SET work_unit_id = "
    "(SELECT id FROM jobs.work_units WHERE state = 'succeeded' LIMIT 1) WHERE outcome = 'none'",
    # The checkpoint judged incompatible is released, then reused anyway.
    "released_reuse": "INSERT INTO jobs.checkpoint_releases SELECT checkpoint_id, 'superseded', "
    "now() - interval '1 minute' FROM jobs.checkpoint_decisions WHERE outcome = 'incompatible'; "
    "INSERT INTO jobs.checkpoint_decisions SELECT gen_random_uuid(), attempt_id, work_unit_id, "
    "checkpoint_id, compat_digest, 'reused', '{}', now() FROM jobs.checkpoint_decisions "
    "WHERE outcome = 'incompatible'",
    "admission_snapshot": "UPDATE jobs.scheduler_decisions SET decided_at = decided_at "
    "- interval '1 second' WHERE kind = 'admission'",
    "retry_budget": "UPDATE jobs.work_units SET attempts = 9 WHERE state = 'failed'",
    "item_state": "UPDATE jobs.items SET state = 'succeeded' WHERE state = 'running'",
    "item_chain": f"UPDATE jobs.work_units SET stage = 1 WHERE id = {RUNNING}",
    # The running image looks like it never got into the window.
    "item_waiting": "UPDATE jobs.items SET admitted_at = NULL, state = 'pending' "
    "WHERE state = 'running'",
    "item_window": "UPDATE jobs.items SET admitted_at = NULL, state = 'pending' "
    "WHERE state = 'running'",
    "item_cancel": "UPDATE jobs.items SET cancel_requested_at = now() WHERE state = 'cancelled'; "
    "UPDATE jobs.work_units SET state = 'pending' WHERE state = 'cancelled'",
    "job_pause": "UPDATE jobs.jobs SET paused = true, paused_at = now() WHERE state = 'partial'",
    "item_pause": "UPDATE jobs.items SET paused_at = now() - interval '1 hour', "
    "revision = revision + 1 WHERE state = 'running'",
    "item_result": "UPDATE jobs.items SET result_ref = 'artifacts://other' "
    "WHERE state = 'succeeded'",
    "job_outcome": "UPDATE jobs.jobs SET state = 'succeeded', progress = 1 WHERE id = "
    f"(SELECT job_id FROM jobs.work_units WHERE id = {RUNNING})",
    "job_progress": "UPDATE jobs.jobs SET progress = 0.5 WHERE state = 'partial'",
    "event_sequence": "DELETE FROM jobs.job_events WHERE sequence = 2",
    "event_outbox": "DELETE FROM jobs.outbox WHERE id = (SELECT id FROM jobs.outbox "
    "WHERE kind = 'JobEvent' ORDER BY created_at LIMIT 1)",
}


def test_every_check_has_a_corruption():
    assert set(CORRUPTIONS) == set(CHECKS)


@pytest.mark.parametrize("check", sorted(CORRUPTIONS))
def test_epic_016_superficie_violation_fails_the_command(history, capsys, check):
    _jobs, _plans, _done, dsn = history
    unguarded(dsn, CORRUPTIONS[check])
    code, report = reconcile(dsn, capsys)
    assert code == 1 and report["ok"] is False
    found = report["checks"][check]
    assert found["violations"] >= 1
    assert 1 <= len(found["sample"]) <= 5


def test_samples_are_capped_but_the_count_is_not(history, capsys):
    jobs, plans, _done, dsn = history
    for _ in range(7):
        jobs.create(ACTOR, PROJECT, key("many"), plans.add(PROJECT, units=1), "direct")
    unguarded(dsn, "UPDATE jobs.jobs SET progress = 0.5 WHERE state = 'queued'")
    _code, report = reconcile(dsn, capsys)
    assert report["checks"]["job_progress"]["violations"] == 7
    assert len(report["checks"]["job_progress"]["sample"]) == 5


def test_unreachable_database_fails_closed(capsys):
    dsn = "postgresql://nobody@127.0.0.1:1/jobs_unreachable"
    code, report = reconcile(dsn, capsys)
    assert code == 1
    assert report == {"error": "authority_unavailable", "ok": False}


@pytest.mark.parametrize(
    "corruption",
    (
        CORRUPTIONS["checkpoint_decision_binding"],
        # The incompatible decision now names a checkpoint of another unit.
        "INSERT INTO jobs.checkpoints SELECT gen_random_uuid(), u.id, a.id, u.spec_digest, "
        "c.compat_digest, 'checkpoints://other', now(), c.manifest, c.content_digest "
        "FROM jobs.checkpoints c, jobs.work_units u JOIN jobs.attempts a ON a.work_unit_id = u.id "
        "WHERE u.state = 'running'; UPDATE jobs.checkpoint_decisions SET checkpoint_id = "
        "(SELECT id FROM jobs.checkpoints WHERE ref = 'checkpoints://other') "
        "WHERE outcome = 'incompatible'",
    ),
)
def test_a_decision_is_bound_by_its_attempt_and_by_its_checkpoint(history, capsys, corruption):
    _jobs, _plans, _done, dsn = history
    unguarded(dsn, corruption)
    code, report = reconcile(dsn, capsys)
    assert code == 1
    assert report["checks"]["checkpoint_decision_binding"]["violations"] == 1
