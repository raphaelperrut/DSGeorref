"""EPIC-068 (#232): the canonical evidence of REQ-SCH-001, 002, 003 (Lote 1) and 004 (Lote 3).

Each test is the one its requirement names, and puts together on a real PostgreSQL what
EPIC-018 and EPIC-019 built rule by rule:

- REQ-SCH-001: classes, weighted fairness and aging, with no starvation and no budget
  ignored, as one project floods the machine while another, and interactive work, arrive;
- REQ-SCH-002: a hierarchical DAG under a bounded window, backpressure, fenced leases and
  safe boundaries;
- REQ-SCH-003: GPU leases per device, VRAM budgets and a CPU fallback only when allowed
  and recorded. Model residency on the GPU belongs to EPIC-052 and is not exercised here;
- REQ-SCH-004: an administrator's project quota contains a project, the interactive
  reserve and the circuit breaker hold whatever the priority, and the priority each run
  had and every quota change stay audited.
"""

import uuid

import psycopg
import pytest
from conftest import GIB, seed_capacity
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    build_quotas,
    resource_document,
    snapshot_source,
)
from dsgeorref.contexts.job_orchestration.application.jobs.governor import Governor
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, Plan, UnitSpec
from dsgeorref.contexts.operations_audit.domain.hardware.model import GpuDevice

ACTOR = uuid.uuid4()
NOISY, QUIET, PREVIEWS = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def create(service, project, images, stages=1, resource_class="standard", kind="test.ok"):
    jobs, plans, _dsn = service
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(kind, f"plan://{plan_id}/{image}/{stage}", resource_class, item=image)
        for image in images
        for stage in range(stages)
    )
    plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ACTOR, project, f"canonical-{uuid.uuid4().hex}", plan_id, "direct")


def ready_now(dsn):
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() - interval '1 second', "
        "revision = revision + 1 WHERE state = 'pending'",
    )


def where(dsn, lease):
    return sql(
        dsn,
        "SELECT i.key, u.stage FROM jobs.work_units u JOIN jobs.items i ON i.id = u.item_id "
        "WHERE u.id = %s",
        (lease.unit_id,),
    )[0]


def test_class_aware_weighted_fair_scheduler_aging_and_no_starvation(service):
    """A project floods the machine; another arrives later and is not starved; interactive
    work finds room in its reserve; nothing ever runs past the budget. Aging of a large
    stage against newer small ones: test_fairness.py (an aged large stage is admitted)."""
    _jobs, _plans, dsn = service
    seed_capacity(dsn, cores=4)  # two standard stages at a time; interactive has a reserve
    engine = build_engine(dsn, "canonical-fair")
    noisy = create(service, NOISY, [f"n{i}" for i in range(8)])
    running = [engine.acquire(), engine.acquire()]
    assert all(lease is not None and lease.job_id == noisy["id"] for lease in running)
    assert engine.acquire() is None  # with nobody else waiting, one project may fill it

    quiet = create(service, QUIET, ["q0", "q1"])
    assert engine.acquire() is None  # the machine is full: the newcomer waits ...
    preview = create(service, PREVIEWS, ["p0"], resource_class="interactive")
    ready_now(dsn)
    interactive = engine.acquire()
    assert interactive is not None and interactive.job_id == preview["id"]  # ... previews don't

    admitted = []
    while running or sql(dsn, "SELECT 1 FROM jobs.work_units WHERE state = 'pending'"):
        if running:
            engine.succeed(running.pop(0), "artifacts://out")
        ready_now(dsn)
        while (lease := engine.acquire()) is not None:
            admitted.append(lease.job_id)
            running.append(lease)
            reserved = sql(
                dsn,
                "SELECT coalesce(sum(reserved_cpu_millicores), 0) FROM jobs.attempts "
                "WHERE state = 'running'",
            )[0][0]
            assert reserved <= 3200  # 4 cores minus the headroom: never past the budget
    # The newcomer was not starved behind the six stages the noisy project still had:
    # under contention each project holds at most its share, so the two alternate and
    # the quiet one is done by the third admission, not after the noisy one's sixth.
    assert admitted[0] == quiet["id"]
    assert admitted[:3].count(quiet["id"]) == 2
    assert admitted.count(noisy["id"]) == 6
    engine.succeed(interactive, "artifacts://preview")


def test_hierarchical_dag_chunk_limits_backpressure_leases_and_safe_boundaries(service):
    _jobs, _plans, dsn = service
    seed_capacity(dsn)  # a machine large enough that only the batch rules hold work back
    engine = build_engine(dsn, "canonical-dag")
    job = create(service, NOISY, [f"img-{i:02d}" for i in range(12)], stages=3)
    # Backpressure: the window of the batch admits 8 images; each runs only its first stage.
    leases = []
    while (lease := engine.acquire()) is not None:
        leases.append(lease)
    assert len(leases) == 8 and {where(dsn, lease)[1] for lease in leases} == {0}
    admitted = sql(
        dsn,
        "SELECT count(*) FROM jobs.items WHERE job_id = %s AND admitted_at IS NOT NULL",
        (job["id"],),
    )
    assert admitted == [(8,)]
    # The DAG: a stage leaves blocked only once the stage before it succeeded.
    first = leases.pop(0)
    image = where(dsn, first)[0]
    engine.succeed(first, "artifacts://stage-0")
    nxt = engine.acquire()
    assert where(dsn, nxt) == (image, 1)
    # When an image ends, exactly one waiting image takes its place in the window.
    engine.succeed(nxt, "artifacts://stage-1")
    last = engine.acquire()
    assert where(dsn, last) == (image, 2)
    engine.succeed(last, "artifacts://stage-2")
    open_admitted = (
        "SELECT count(*) FROM jobs.items WHERE job_id = %s AND admitted_at IS NOT NULL "
        "AND state IN ('pending', 'running')"
    )
    assert sql(dsn, open_admitted, (job["id"],)) == [(8,)]
    nxt = engine.acquire()
    assert where(dsn, nxt) == ("img-08", 0)
    assert engine.acquire() is None  # the other 7 open images are already running
    # Fenced leases: a lease that expired commits nothing, even late.
    sql(
        dsn,
        "UPDATE jobs.work_units SET lease_expires_at = now() - interval '1 second', "
        "revision = revision + 1 WHERE id = %s",
        (nxt.unit_id,),
    )
    with pytest.raises(JobError) as lost:
        engine.succeed(nxt, "artifacts://late")
    assert lost.value.code == "lease_lost"
    # Safe boundaries: running work learns of a cancellation at its next heartbeat.
    _jobs_service = service[0]
    _jobs_service.request_cancel(ACTOR, job["id"], f"cancel-{uuid.uuid4().hex}")
    assert all(engine.heartbeat(lease) for lease in leases)


def gpu(index, memory):
    return GpuDevice(index, f"canonical-{index}", memory, memory, "test")


def test_device_aware_gpu_leases_vram_budgets_model_residency_and_explicit_fallback(service):
    _jobs, _plans, dsn = service
    document = resource_document()
    # geo.dense asks 1.5 GiB of VRAM and has a CPU implementation; geo.only has none.
    document["kinds"]["geo.dense"] = dict(document["classes"]["gpu"], vram_bytes=int(1.5 * GIB))
    document["kinds"]["geo.only"] = dict(document["classes"]["gpu"], vram_bytes=int(1.5 * GIB))
    document["fallback"]["denied_kinds"] = ["geo.only"]
    # No capacity cache: the test changes the machine between two admissions.
    governor = Governor(ResourceProfile.load(document), snapshot_source(dsn), cache_seconds=0)
    seed_capacity(dsn, gpus=(gpu(0, 3 * GIB), gpu(1, 3 * GIB)))  # 2.4 GiB usable on each
    engine = build_engine(dsn, "canonical-gpu", governor=governor)
    create(service, NOISY, ["a", "b", "c"], resource_class="gpu", kind="geo.only")
    first, second = engine.acquire(), engine.acquire()
    # Device-aware leases: one stage per device, VRAM never pooled across devices.
    assert {first.placement["gpuDevice"], second.placement["gpuDevice"]} == {0, 1}
    assert engine.acquire() is None
    assert sql(dsn, "SELECT wait_reason FROM jobs.work_units WHERE state = 'pending'") == [
        ("vram",)
    ]
    # Fallback only when allowed: a kind without CPU implementation keeps waiting even on
    # a machine with no GPU at all ...
    seed_capacity(dsn)  # the latest snapshot: no GPU
    ready_now(dsn)
    assert engine.acquire() is None
    # ... while a kind that has one runs on CPU, and says so.
    dense = create(service, QUIET, ["d"], resource_class="gpu", kind="geo.dense")
    fell = engine.acquire()
    assert fell is not None and fell.placement == {"gpuDevice": None, "fallback": "cpu"}
    (payload,) = sql(
        dsn,
        "SELECT payload FROM jobs.job_events WHERE job_id = %s AND type = 'UnitFellBack'",
        (dense["id"],),
    )[0]
    assert (payload["from"], payload["to"]) == ("gpu", "standard")


def key():
    return f"canonical-{uuid.uuid4().hex}"


def expire(dsn, engine, leases):
    ids = [lease.unit_id for lease in leases]
    sql(
        dsn,
        "UPDATE jobs.work_units SET lease_expires_at = now() - interval '1 second', "
        "revision = revision + 1 WHERE id = ANY(%s)",
        (ids,),
    )
    assert engine.recover()["expired"] == len(ids)


def test_policy_quotas_reservations_circuit_breakers_containment_and_effective_priority_audit(
    service,
):
    jobs, _plans, dsn = service
    # Projects of this test alone: the quota must not reach the other canonical tests.
    noisy_project, quiet_project, flaky_project = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    seed_capacity(dsn, cores=16)  # room for many standard stages: only policy holds them
    engine, quotas = build_engine(dsn, "canonical-sch-004"), build_quotas(dsn)
    # Quotas are the administrator's, and never grant more than the global share.
    with pytest.raises(JobError):
        quotas.set(ACTOR, noisy_project, 0.9, None, key())
    quotas.set(ACTOR, noisy_project, None, 2, key())
    noisy = create(service, noisy_project, [f"n{i}" for i in range(4)])
    jobs.set_priority(ACTOR, noisy["id"], "high", key())
    # Containment: two stages run and the third waits, though the machine has room, nobody
    # else waits and the job has high priority: a priority never relaxes a quota.
    running = [engine.acquire(), engine.acquire()]
    assert engine.acquire() is None
    waiting = "SELECT wait_reason FROM jobs.work_units WHERE job_id = %s AND state = 'pending'"
    assert set(sql(dsn, waiting, (noisy["id"],))) == {("project_quota",)}
    # Another project is not contained by it.
    quiet = create(service, quiet_project, ["q"])
    ready_now(dsn)
    assert engine.acquire().job_id == quiet["id"]
    # Reservations: interactive work is exempt from the quota and keeps its reserve.
    preview = create(service, noisy_project, ["p"], resource_class="interactive")
    assert engine.acquire(classes=("interactive",)).job_id == preview["id"]
    # Circuit breakers hold whatever the priority: a kind that keeps losing leases waits.
    flaky = create(service, flaky_project, ["f0", "f1", "f2", "f3"], kind="test.flaky")
    jobs.set_priority(ACTOR, flaky["id"], "high", key())
    lost = [engine.acquire() for _ in range(3)]
    assert {lease.job_id for lease in lost} == {flaky["id"]}
    expire(dsn, engine, lost)
    ready_now(dsn)
    assert engine.acquire() is None
    assert set(sql(dsn, waiting, (flaky["id"],))) == {("circuit_open",)}
    # Effective priority: each attempt keeps the priority its job had when it started.
    jobs.set_priority(ACTOR, noisy["id"], "low", key())
    engine.succeed(running[0], "artifacts://n")
    ready_now(dsn)
    later = engine.acquire()
    assert later.job_id == noisy["id"]
    priorities = sql(
        dsn,
        "SELECT a.priority FROM jobs.attempts a WHERE a.job_id = %s ORDER BY a.started_at",
        (noisy["id"],),
    )
    assert priorities == [("high",), ("high",), ("low",)]
    changes = sql(
        dsn,
        "SELECT payload->>'from', payload->>'to', payload->>'actor' FROM jobs.job_events "
        "WHERE job_id = %s AND type = 'JobPriorityChanged' ORDER BY sequence",
        (noisy["id"],),
    )
    assert changes == [("normal", "high", str(ACTOR)), ("high", "low", str(ACTOR))]
    # Every quota change is audited, and the audit cannot be rewritten.
    quotas.set(ACTOR, noisy_project, 0.3, 2, key())
    shown = quotas.get(noisy_project)
    assert (shown["share"], shown["max_stages"], shown["revision"]) == (0.3, 2, 2)
    assert [(c["revision"], c["max_stages_to"]) for c in shown["changes"]] == [(2, 2), (1, 2)]
    for statement in (
        "UPDATE jobs.project_quota_changes SET max_stages_to = 99",
        "DELETE FROM jobs.project_quota_changes",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            sql(dsn, statement)
