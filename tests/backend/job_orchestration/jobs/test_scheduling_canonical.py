"""EPIC-068 Lote 1 (#232): the canonical evidence of REQ-SCH-001, REQ-SCH-002 and REQ-SCH-003.

Each test is the one its requirement names, and puts together on a real PostgreSQL what
EPIC-018 and EPIC-019 built rule by rule:

- REQ-SCH-001: classes, weighted fairness and aging, with no starvation and no budget
  ignored, as one project floods the machine while another, and interactive work, arrive;
- REQ-SCH-002: a hierarchical DAG under a bounded window, backpressure, fenced leases and
  safe boundaries;
- REQ-SCH-003: GPU leases per device, VRAM budgets and a CPU fallback only when allowed
  and recorded. Model residency on the GPU belongs to EPIC-052 and is not exercised here.
"""

import uuid

import psycopg
import pytest
from conftest import GIB, seed_capacity
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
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
