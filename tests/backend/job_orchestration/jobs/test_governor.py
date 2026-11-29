"""EPIC-019 Lote 1: the Resource Governor admits a stage only if it fits (REQ-RES-001, DIS-002).

Rules on their own, then on a real PostgreSQL: the reservation rides on the attempt, a
stage that does not fit waits with its reason and spends no attempt, admissions are
serialized, and no fresh hardware snapshot admits nothing.
"""

import json
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from conftest import GIB, seed_capacity
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    build_governor,
    resource_document,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.application.jobs.governor import Governor
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import (
    Capacity,
    Demand,
    ResourceProfile,
    decide,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, Plan, UnitSpec

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def key(label):
    return f"{label}-{uuid.uuid4().hex}"


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def snapshot(cores=4, memory=16 * GIB, disk=100 * GIB, gpus=()):
    return {
        "cpu": {"logicalCores": cores, "architecture": "x86_64", "model": "t"},
        "memory": {"totalBytes": memory, "availableBytes": memory},
        "disk": {"workspace_objects": {"totalBytes": disk, "freeBytes": disk}},
        "gpu": {"state": "present", "devices": list(gpus)} if gpus else None,
    }


# Rules --------------------------------------------------------------------------------------


def test_the_repository_profile_declares_every_resource_class():
    profile = resource_profile()
    assert set(profile.classes) == {"interactive", "standard", "batch", "gpu"}
    assert resource_document()["provisional"] is True  # until EPIC-040 calibrates it
    assert profile.demand("classic.match", "standard") == profile.classes["standard"]


@pytest.mark.parametrize(
    "change",
    (
        lambda d: d["classes"].pop("gpu"),
        lambda d: d["classes"]["standard"].pop("vram_bytes"),
        lambda d: d["classes"]["standard"].update(memory_bytes=-1),
        lambda d: d["capacity"].update(headroom_ratio=1),
        lambda d: d["admission"].update(defer_seconds=0),
    ),
)
def test_an_untrusted_profile_is_refused(change):
    document = resource_document()
    change(document)
    with pytest.raises(JobError):
        ResourceProfile.load(document)


def test_a_declared_kind_overrides_its_class():
    document = resource_document()
    document["kinds"]["geo.match"] = dict(document["classes"]["standard"], memory_bytes=3 * GIB)
    profile = ResourceProfile.load(document)
    assert profile.demand("geo.match", "standard").memory_bytes == 3 * GIB
    assert profile.demand("geo.other", "standard") == profile.classes["standard"]


def test_capacity_is_the_snapshot_minus_the_headroom():
    profile = resource_profile()
    gpu = {"memoryTotalBytes": 10 * GIB}
    budget = profile.capacity(NOW, snapshot(gpus=[gpu])).budget
    assert budget == Demand(
        memory_bytes=int(16 * GIB * 0.8),
        cpu_millicores=3200,
        temp_disk_bytes=int(100 * GIB * 0.8),
        vram_bytes=int(10 * GIB * 0.8),
    )
    # What the snapshot does not report has no budget.
    bare = snapshot()
    bare["disk"] = {}
    assert profile.capacity(NOW, bare).budget.temp_disk_bytes == 0
    assert profile.capacity(NOW, snapshot()).budget.vram_bytes == 0


def test_decide_names_the_first_resource_that_does_not_fit():
    profile = resource_profile()
    capacity = Capacity(NOW, Demand(4 * GIB, 2000, 10 * GIB, 0))
    one = Demand(1 * GIB, 1000, 1 * GIB, 0)
    assert decide(profile, capacity, Demand(), one, NOW) is None
    assert decide(profile, capacity, one, one, NOW) is None
    assert decide(profile, capacity, one + one, one, NOW) == "cpu"
    assert decide(profile, capacity, Demand(4 * GIB), one, NOW) == "memory"
    assert decide(profile, capacity, Demand(), Demand(vram_bytes=1), NOW) == "vram"
    # A stage that needs none of a resource is never blocked by it.
    assert decide(profile, Capacity(NOW, Demand(4 * GIB, 2000, 10 * GIB, 0)), one, one, NOW) is None
    assert decide(profile, None, Demand(), one, NOW) == "capacity_unknown"
    old = Capacity(NOW - timedelta(seconds=301), capacity.budget)
    assert decide(profile, old, Demand(), one, NOW) == "capacity_stale"


def test_a_failing_capacity_source_admits_nothing():
    def broken():
        raise OSError("database down")

    assert Governor(resource_profile(), broken).capacity() is None


# On PostgreSQL ------------------------------------------------------------------------------


def create(service, images, resource_class="standard", mode="direct", kind="test.ok"):
    jobs, plans, _dsn = service
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(kind, f"plan://{plan_id}/{image}", resource_class, item=image) for image in images
    )
    plans.known[(PROJECT, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ACTOR, PROJECT, key("gov"), plan_id, mode)


def small_machine(dsn, cores=2, **sizes):
    """2 cores: a budget of 1600 millicores, so one standard stage (1000) at a time."""
    seed_capacity(dsn, cores=cores, memory=sizes.get("memory", 64 * GIB), disk=100 * GIB)


def ready_now(dsn):
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() - interval '1 second', "
        "revision = revision + 1 WHERE state = 'pending'",
    )


def test_req_res_001_a_stage_that_does_not_fit_waits_without_spending_an_attempt(service):
    _jobs, _plans, dsn = service
    small_machine(dsn)
    job = create(service, ["a", "b"])
    engine = build_engine(dsn, "worker-g")
    first = engine.acquire()
    assert first is not None
    assert engine.acquire() is None  # b does not fit next to a
    waiting = sql(
        dsn,
        "SELECT state, attempts, wait_reason, not_before > now() FROM jobs.work_units "
        "WHERE job_id = %s AND id <> %s",
        (job["id"], first.unit_id),
    )
    assert waiting == [("pending", 0, "cpu", True)]
    deferred = sql(
        dsn,
        "SELECT payload FROM jobs.job_events WHERE job_id = %s AND type = 'UnitDeferred'",
        (job["id"],),
    )
    assert [row[0]["reason"] for row in deferred] == ["cpu"]
    ready_now(dsn)
    assert engine.acquire() is None  # still no room: same reason, no new event
    assert len(sql(dsn, "SELECT 1 FROM jobs.job_events WHERE type = 'UnitDeferred'")) == 1
    engine.succeed(first, "artifacts://a")
    ready_now(dsn)
    second = engine.acquire()
    assert second is not None
    assert sql(dsn, "SELECT wait_reason FROM jobs.work_units WHERE id = %s", (second.unit_id,)) == [
        (None,)
    ]


def test_the_reservation_rides_on_the_attempt_and_ends_with_it(service):
    _jobs, _plans, dsn = service
    standard = resource_profile().classes["standard"]
    create(service, ["a"])
    engine = build_engine(dsn, "worker-r")
    lease = engine.acquire()
    with PostgresJobsUnitOfWork(dsn)() as store:
        assert Demand(**store.reserved()) == standard
    engine.succeed(lease, "artifacts://a")
    with PostgresJobsUnitOfWork(dsn)() as store:
        assert Demand(**store.reserved()) == Demand()
    # The attempt keeps what it held, and the database refuses to change it.
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(dsn, "UPDATE jobs.attempts SET reserved_memory_bytes = 0, state = 'running'")


def test_no_fresh_snapshot_admits_nothing(service):
    _jobs, _plans, dsn = service
    create(service, ["a"])
    document = resource_document()
    document["capacity"]["max_snapshot_age_seconds"] = 1
    strict = build_governor(dsn, ResourceProfile.load(document))
    time.sleep(1.2)  # the snapshot is append-only evidence; let it age instead
    assert build_engine(dsn, "worker-s", governor=strict).acquire() is None
    assert sql(dsn, "SELECT wait_reason FROM jobs.work_units") == [("capacity_stale",)]
    sql(dsn, "TRUNCATE operations.hardware_snapshots")
    ready_now(dsn)
    assert build_engine(dsn, "worker-u").acquire() is None
    assert sql(dsn, "SELECT wait_reason FROM jobs.work_units") == [("capacity_unknown",)]


def test_a_gpu_stage_with_no_cpu_fallback_waits_on_a_machine_without_gpu(service):
    # Lote 3 lets other gpu stages fall back to CPU (test_devices.py); a denied kind waits.
    _jobs, _plans, dsn = service
    document = resource_document()
    document["fallback"]["denied_kinds"] = ["test.ok"]
    governor = build_governor(dsn, ResourceProfile.load(document))
    create(service, ["a"], resource_class="gpu")
    assert build_engine(dsn, "worker-v", governor=governor).acquire() is None
    assert sql(dsn, "SELECT wait_reason FROM jobs.work_units") == [("vram",)]


def test_worker_mode_offers_a_deferred_stage_again_later(service):
    _jobs, _plans, dsn = service
    small_machine(dsn)
    job = create(service, ["a", "b"], mode="worker")
    offers = "SELECT payload, available_at FROM jobs.outbox WHERE kind = 'TaskReady' "
    offers += "AND aggregate_id = %s ORDER BY created_at, id"
    first, second = sql(dsn, offers, (job["id"],))
    engine = build_engine(dsn, "worker-w")
    assert engine.claim(first[0]) is not None
    assert engine.claim(second[0]) is None  # does not fit: deferred
    again = sql(dsn, offers, (job["id"],))
    assert len(again) == 3
    assert again[-1][1] - again[1][1] >= timedelta(seconds=4)  # offered after defer_seconds
    assert again[-1][0]["work_unit_id"] == second[0]["work_unit_id"]
    assert again[-1][0]["attempt_id"] != second[0]["attempt_id"]


def test_two_leases_at_once_never_overcommit(service):
    _jobs, _plans, dsn = service
    small_machine(dsn)
    # Four jobs: their row locks do not serialize each other, only the governor lock does.
    for name in "abcd":
        create(service, [name])
    leases, barrier = [], threading.Barrier(4)

    def lease(name):
        engine = build_engine(dsn, name)
        barrier.wait()
        leases.append(engine.acquire())

    threads = [threading.Thread(target=lease, args=(f"w{n}",)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(lease is not None for lease in leases) == 1
    assert sql(dsn, "SELECT count(*) FROM jobs.attempts WHERE state = 'running'") == [(1,)]


def test_an_engine_without_governor_admits_as_before(service):
    _jobs, _plans, dsn = service
    small_machine(dsn)
    create(service, ["a", "b", "c"])
    plain = Engine(PostgresJobsUnitOfWork(dsn), "plain")
    assert all(plain.acquire() is not None for _ in range(3))
    reserved = sql(dsn, "SELECT sum(reserved_memory_bytes) FROM jobs.attempts")
    assert reserved == [(0,)]


def test_the_governor_reads_the_snapshot_bc_014_recorded(service):
    _jobs, _plans, dsn = service
    small_machine(dsn, cores=8)
    capacity = build_governor(dsn).capacity()
    assert capacity is not None and capacity.budget.cpu_millicores == 6400
    (resources,) = sql(
        dsn, "SELECT resources FROM operations.hardware_snapshots ORDER BY recorded_at DESC LIMIT 1"
    )[0]
    assert json.loads(json.dumps(resources))["cpu"]["logicalCores"] == 8


def test_a_returned_reservation_wakes_the_oldest_waiting_stage(service):
    # Lote 3: a deferred stage does not sit out defer_seconds once room is back.
    _jobs, _plans, dsn = service
    small_machine(dsn)
    job = create(service, ["a", "b"])
    engine = build_engine(dsn, "worker-k")
    first = engine.acquire()
    assert engine.acquire() is None  # b deferred by 5 s
    engine.succeed(first, "artifacts://a")
    second = engine.acquire()  # no ready_now: the success offered b again
    assert second is not None and second.job_id == job["id"]


def test_in_worker_mode_a_returned_reservation_offers_the_waiting_stage_now(service):
    _jobs, _plans, dsn = service
    small_machine(dsn)
    job = create(service, ["a", "b"], mode="worker")
    offers = "SELECT payload, available_at FROM jobs.outbox WHERE kind = 'TaskReady' "
    offers += "AND aggregate_id = %s ORDER BY created_at, id"
    first, second = sql(dsn, offers, (job["id"],))
    engine = build_engine(dsn, "worker-x")
    lease = engine.claim(first[0])
    assert engine.claim(second[0]) is None  # deferred: offered again in 5 s
    engine.succeed(lease, "artifacts://a")
    latest = sql(dsn, offers, (job["id"],))[-1]
    assert latest[0]["work_unit_id"] == second[0]["work_unit_id"]
    assert latest[1] <= sql(dsn, "SELECT now()")[0][0]  # available at once
    assert engine.claim(latest[0]) is not None
