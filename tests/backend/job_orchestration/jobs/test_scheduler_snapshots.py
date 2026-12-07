"""EPIC-104 Lote 1 (REQ-SRP-001): every scheduler decision worth replaying is recorded.

An admission records the whole Resource Governor decision with its inputs, bound to the
attempt it opened; a deferral, when its reason changes; a retry decision, when an attempt
ends by failure or lost lease. Snapshots follow scheduler-snapshot/1, name the profiles by
version and digest and carry no payload reference, actor or secret.
"""

import json
import uuid

import psycopg
import pytest
from conftest import ROOT
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    CONTRACT,
    build_engine,
    resource_document,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.application.jobs.governor import Governor
from dsgeorref.contexts.job_orchestration.domain.jobs.scheduling import profile_ref
from jsonschema import Draft202012Validator

SCHEMA = Draft202012Validator(
    json.loads(
        (
            ROOT / "contracts/contexts/job_orchestration/job"
            / "snapshots-replay-e-bundles-do-scheduler/scheduler-snapshot.schema.json"
        ).read_text(encoding="utf-8")
    )
)  # fmt: skip
ACTOR = "6b7e4a52-1c0e-4c1f-9a51-3f0f6c2b8d11"


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else []


def decisions(dsn):
    rows = sql(
        dsn,
        "SELECT kind, outcome, attempt_id, work_unit_id, snapshot FROM jobs.scheduler_decisions "
        "ORDER BY decided_at, id",
    )
    for row in rows:
        SCHEMA.validate(row[4])  # every recorded snapshot is scheduler-snapshot/1
    return rows


def create(service, project, units=1, resource_class="standard"):
    jobs, plans, _dsn = service
    plan = plans.add(project, units=units, resource_class=resource_class)
    return jobs.create(uuid.UUID(ACTOR), project, f"key-{plan}", plan, "direct")


def ready_now(dsn):
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() - interval '1 second', "
        "revision = revision + 1",
    )


def test_scheduler_execution_snapshot_selective_immutable_redacted_and_versioned(service, engine):
    """REQ-SRP-001 canonical evidence: each admitted attempt records what the governor saw."""
    _jobs, _plans, dsn = service
    project = uuid.uuid4()
    job = create(service, project, units=2)
    lease = engine.acquire()
    ((kind, outcome, attempt_id, unit_id, snapshot),) = decisions(dsn)
    assert (kind, outcome, attempt_id, unit_id) == ("admission", "admitted", lease.attempt_id,
                                                    lease.unit_id)  # fmt: skip
    assert snapshot["profiles"] == {"resource": profile_ref(resource_document())}
    (spec,) = sql(dsn, "SELECT spec_digest FROM jobs.work_units WHERE id = %s", (unit_id,))[0]
    assert snapshot["plan"] == {
        "planId": str(job["plan_id"]),
        "planVersion": job["plan_version"],
        "specDigest": spec,
    }
    assert snapshot["runner"] == {"owner": "worker-a", "executionMode": "direct"}
    candidate = snapshot["input"]["candidate"]
    assert (candidate["unitId"], candidate["projectId"]) == (str(unit_id), str(project))
    assert snapshot["input"]["capacity"]["budget"]["memory_bytes"] > 0
    # The other stage of the job waits in the view the governor weighed.
    assert snapshot["outcome"]["reason"] is None
    reserved = sql(
        dsn,
        "SELECT reserved_memory_bytes, reserved_cpu_millicores, reserved_temp_disk_bytes, "
        "reserved_vram_bytes, started_at FROM jobs.attempts WHERE id = %s",
        (attempt_id,),
    )[0]
    need = snapshot["outcome"]["need"]
    assert tuple(need[k] for k in ("memory_bytes", "cpu_millicores", "temp_disk_bytes",
                                   "vram_bytes")) == reserved[:4]  # fmt: skip
    (decided_at,) = sql(
        dsn, "SELECT decided_at FROM jobs.scheduler_decisions WHERE kind = 'admission'"
    )[0]
    assert decided_at == reserved[4]
    text = json.dumps(snapshot)
    assert "plan://" not in text and ACTOR not in text  # no payload ref, no actor
    with pytest.raises(psycopg.errors.CheckViolation):  # immutable
        sql(dsn, "UPDATE jobs.scheduler_decisions SET snapshot = '{}'::jsonb")


def test_a_waiting_stage_records_each_new_reason_once(service):
    _jobs, _plans, dsn = service
    create(service, uuid.uuid4())
    blind = build_engine(dsn, "blind", governor=Governor(resource_profile(), lambda: None))
    for _ in range(2):
        assert blind.acquire() is None  # no capacity snapshot: nothing is admitted
        ready_now(dsn)
    ((kind, outcome, attempt_id, _unit, snapshot),) = decisions(dsn)
    assert (kind, outcome, attempt_id) == ("deferral", "capacity_unknown", None)
    assert snapshot["input"]["capacity"] is None
    assert snapshot["outcome"]["reason"] == "capacity_unknown"
    assert snapshot["profiles"] == {"resource": {"version": None, "digest": None}}
    build_engine(dsn, "seeing").acquire()
    assert [row[:2] for row in decisions(dsn)] == [
        ("deferral", "capacity_unknown"),
        ("admission", "admitted"),
    ]


def test_failures_and_lost_leases_record_the_retry_decision(service, engine):
    _jobs, _plans, dsn = service
    create(service, uuid.uuid4())
    first = engine.acquire()
    engine.fail(first, "transient", "stage_timeout")
    ready_now(dsn)
    second = engine.acquire()
    sql(
        dsn,
        "UPDATE jobs.work_units SET lease_expires_at = now() - interval '1 second', "
        "revision = revision + 1 WHERE state = 'running'",
    )
    engine.recover()
    ready_now(dsn)
    engine.fail(engine.acquire(), "permanent", "bad_input")
    retries = [(row[1], row[2], row[4]) for row in decisions(dsn) if row[0] == "retry"]
    assert [(outcome, attempt) for outcome, attempt, _ in retries][:2] == [
        ("pending", first.attempt_id),
        ("pending", second.attempt_id),
    ]
    assert retries[2][0] == "failed"
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    policy = profile_ref({"version": contract["version"], "retry": contract["retry"]})
    inputs = [(s["input"]["failureClass"], s["input"]["attempts"]) for *_, s in retries]
    assert inputs == [("transient", 1), ("lease_expired", 2), ("permanent", 3)]
    for _outcome, _attempt, snapshot in retries:
        assert snapshot["profiles"] == {"retry": policy}
        assert snapshot["outcome"]["target"] == _outcome
        assert snapshot["runner"]["owner"] == "worker-a"
    assert retries[0][2]["outcome"]["delaySeconds"] > 0


DECIDE = (
    "INSERT INTO jobs.scheduler_decisions SELECT gen_random_uuid(), {job}, a.work_unit_id, "
    "{attempt}, {kind}, {outcome}, {snapshot}::jsonb, now() FROM jobs.attempts a "
    "JOIN jobs.work_units u ON u.id = a.work_unit_id LIMIT 1"
)
SNAP = """'{"schema": "scheduler-snapshot/1", "kind": "admission"}'"""


@pytest.mark.parametrize(
    ("values", "violation"),
    (
        ({"kind": "'guess'", "outcome": "'memory'", "attempt": "a.id"},
         "scheduler_decisions_kind_check"),
        ({"attempt": "NULL"}, "scheduler_decisions_attempt"),
        ({"kind": "'deferral'", "outcome": "'memory'", "attempt": "a.id"},
         "scheduler_decisions_attempt"),
        ({"outcome": "'memory'"}, "scheduler_decisions_admitted"),
        ({"snapshot": """'{"schema": "other", "kind": "admission"}'"""},
         "scheduler_decisions_snapshot"),
        ({"snapshot": """'{"schema": "scheduler-snapshot/1", "kind": "retry"}'"""},
         "scheduler_decisions_snapshot"),
        ({"job": "gen_random_uuid()"}, "scheduler_decisions_job_id_fkey|unit of its job"),
        ({"attempt": "(SELECT id FROM jobs.attempts WHERE work_unit_id <> a.work_unit_id "
          "LIMIT 1)"}, "an attempt of its unit"),
        ({"kind": "'retry'", "outcome": "'Admitted!'", "attempt": "a.id"},
         "scheduler_decisions_outcome_check"),
    ),
)  # fmt: skip
def test_postgresql_guards_the_snapshots(service, engine, values, violation):
    _jobs, _plans, dsn = service
    create(service, uuid.uuid4(), units=2)
    engine.acquire()
    engine.acquire()
    before = sql(dsn, "SELECT count(*) FROM jobs.scheduler_decisions")
    fields = {
        "job": "u.job_id",
        "attempt": "gen_random_uuid()",
        "kind": "'admission'",
        "outcome": "'admitted'",
        "snapshot": SNAP,
        **values,
    }
    if "attempt" not in values:
        fields["attempt"] = "NULL" if fields["kind"] == "'deferral'" else "a.id"
    with pytest.raises(psycopg.Error, match=violation):
        sql(dsn, DECIDE.format(**fields))
    assert sql(dsn, "SELECT count(*) FROM jobs.scheduler_decisions") == before


def test_the_snapshots_are_append_only(service, engine):
    _jobs, _plans, dsn = service
    create(service, uuid.uuid4())
    engine.acquire()
    for statement in (
        "UPDATE jobs.scheduler_decisions SET outcome = 'memory'",
        "DELETE FROM jobs.scheduler_decisions",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            sql(dsn, statement)
    assert [row[:2] for row in decisions(dsn)] == [("admission", "admitted")]
