"""EPIC-019 Lote 3: VRAM on one GPU device and the recorded CPU fallback (REQ-RES-001).

Rules on their own, then on a real PostgreSQL: VRAM is not pooled across devices, the
attempt names its device, a gpu stage runs on CPU when no device can take it (at once
without GPU, after a wait otherwise) and that fallback is recorded and visible to the
handler; a kind with no CPU implementation keeps waiting.
"""

import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from conftest import GIB, seed_capacity
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    build_governor,
    resource_document,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Runner
from dsgeorref.contexts.job_orchestration.domain.jobs.devices import fallback_due, place
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import Capacity, ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, Plan, UnitSpec
from dsgeorref.contexts.operations_audit.domain.hardware.model import GpuDevice

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
PROFILE = resource_profile()


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def gpu(index, memory):
    return GpuDevice(index, f"test-{index}", memory, memory, "test")


def snapshot(*devices):
    return {
        "cpu": {"logicalCores": 8},
        "memory": {"totalBytes": 64 * GIB},
        "disk": {"workspace_objects": {"freeBytes": 100 * GIB}},
        "gpu": {"state": "present", "devices": list(devices)},
    }


def unit(kind="geo.dense", resource_class="gpu", waited=None):
    since = None if waited is None else NOW - timedelta(seconds=waited)
    return {"kind": kind, "resource_class": resource_class, "waiting_since": since}


# Rules --------------------------------------------------------------------------------------


def test_each_device_has_its_own_vram_budget():
    devices = (
        {"index": 0, "memoryTotalBytes": 10 * GIB},
        {"index": 3, "memoryTotalBytes": 5 * GIB},
    )
    capacity = PROFILE.capacity(NOW, snapshot(*devices))
    assert capacity.devices == ((0, int(10 * GIB * 0.8)), (3, int(5 * GIB * 0.8)))
    assert capacity.budget.vram_bytes == int(15 * GIB * 0.8)


def test_vram_is_placed_on_the_device_with_most_room_and_never_split():
    capacity = Capacity(NOW, PROFILE.classes["gpu"], ((0, 4 * GIB), (1, 6 * GIB)))
    assert place(capacity, {}, 2 * GIB) == 1
    assert place(capacity, {1: 5 * GIB}, 2 * GIB) == 0
    # 3 GiB are free in total (1 + 2), but no single device holds 3 GiB.
    assert place(capacity, {0: 3 * GIB, 1: 4 * GIB}, 3 * GIB) is None
    assert place(Capacity(NOW, PROFILE.classes["gpu"]), {}, 1) is None  # no GPU


def test_a_gpu_stage_falls_back_to_cpu_only_when_no_device_can_take_it():
    without = Capacity(NOW, PROFILE.classes["standard"])
    with_gpu = Capacity(NOW, PROFILE.classes["gpu"], ((0, 4 * GIB),))
    assert fallback_due(PROFILE, without, unit(), "vram", NOW)  # no GPU: at once
    assert not fallback_due(PROFILE, with_gpu, unit(waited=60), "vram", NOW)
    assert fallback_due(PROFILE, with_gpu, unit(waited=120), "vram", NOW)
    assert not fallback_due(PROFILE, with_gpu, unit(), "vram", NOW)  # never waited
    assert not fallback_due(PROFILE, without, unit(), "cpu", NOW)  # CPU would not help
    assert not fallback_due(PROFILE, without, unit(resource_class="standard"), "vram", NOW)
    assert not fallback_due(PROFILE, None, unit(), "vram", NOW)
    denied = resource_document()
    denied["fallback"]["denied_kinds"] = ["geo.dense"]
    assert not fallback_due(ResourceProfile.load(denied), without, unit(), "vram", NOW)


@pytest.mark.parametrize(
    "change",
    (
        lambda f: f.update(to="gpu"),
        lambda f: f.update(to="quantum"),
        lambda f: f.update(after_seconds=0),
        lambda f: f.pop("denied_kinds"),
    ),
)
def test_an_untrusted_fallback_is_refused(change):
    document = resource_document()
    change(document["fallback"])
    with pytest.raises(JobError):
        ResourceProfile.load(document)


# On PostgreSQL ------------------------------------------------------------------------------


def create(service, images, kind="test.ok", resource_class="gpu"):
    jobs, plans, _dsn = service
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(kind, f"plan://{plan_id}/{image}", resource_class, item=image) for image in images
    )
    plans.known[(PROJECT, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ACTOR, PROJECT, f"dev-{uuid.uuid4().hex}", plan_id, "direct")


def governor_with(dsn, change):
    document = resource_document()
    change(document)
    return build_governor(dsn, ResourceProfile.load(document))


def ready_now(dsn):
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() - interval '1 second', "
        "revision = revision + 1 WHERE state = 'pending'",
    )


def gpu_only(document):
    """test.ok asks 1.5 GiB of VRAM and has no CPU implementation."""
    document["kinds"]["test.ok"] = dict(document["classes"]["gpu"], vram_bytes=int(1.5 * GIB))
    document["fallback"]["denied_kinds"] = ["test.ok"]


def test_each_stage_holds_its_vram_on_one_device(service):
    _jobs, _plans, dsn = service
    seed_capacity(dsn, gpus=(gpu(0, 3 * GIB), gpu(1, 3 * GIB)))  # 2.4 GiB each
    engine = build_engine(dsn, "dev-1", governor=governor_with(dsn, gpu_only))
    create(service, ["a", "b", "c"])
    first, second = engine.acquire(), engine.acquire()
    assert {first.placement["gpuDevice"], second.placement["gpuDevice"]} == {0, 1}
    assert first.placement["fallback"] is None
    # 3 + 1.5 GiB fit the 4.8 GiB of both devices, but no device has 1.5 GiB left.
    assert engine.acquire() is None
    assert sql(dsn, "SELECT wait_reason FROM jobs.work_units WHERE state = 'pending'") == [
        ("vram",)
    ]
    devices = sql(dsn, "SELECT gpu_device FROM jobs.attempts ORDER BY gpu_device")
    assert devices == [(0,), (1,)]
    # EPIC-104: the deferral snapshot holds the VRAM the governor saw reserved per device.
    reserved = dict(sql(dsn, "SELECT gpu_device::text, reserved_vram_bytes FROM jobs.attempts"))
    (seen,) = sql(
        dsn,
        "SELECT snapshot->'input'->'devices' FROM jobs.scheduler_decisions WHERE kind = 'deferral'",
    )[0]
    assert seen == reserved and len(seen) == 2
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(dsn, "UPDATE jobs.attempts SET gpu_device = 5 WHERE state = 'running'")


def test_without_gpu_a_stage_runs_on_cpu_and_the_fallback_is_recorded(service):
    _jobs, _plans, dsn = service
    job = create(service, ["a"])
    seen = []

    def handler(envelope, context):
        seen.append(context.placement)
        return "artifacts://a"

    assert Runner(build_engine(dsn, "dev-3"), {"test.ok": handler}).run_once()
    assert seen == [{"gpuDevice": None, "fallback": "cpu"}]
    standard = resource_profile().classes["standard"]
    attempt = sql(
        dsn,
        "SELECT fallback, gpu_device, reserved_vram_bytes, reserved_cpu_millicores "
        "FROM jobs.attempts",
    )
    assert attempt == [("cpu", None, 0, standard.cpu_millicores)]
    (payload,) = sql(
        dsn,
        "SELECT payload FROM jobs.job_events WHERE job_id = %s AND type = 'UnitFellBack'",
        (job["id"],),
    )[0]
    assert {k: payload[k] for k in ("from", "to", "reason")} == {
        "from": "gpu",
        "to": "standard",
        "reason": "vram",
    }
    # EPIC-104: the admission snapshot says it fell back, and why.
    (outcome,) = sql(
        dsn, "SELECT snapshot->'outcome' FROM jobs.scheduler_decisions WHERE kind = 'admission'"
    )[0]
    assert (outcome["fallback"], outcome["firstReason"], outcome["device"]) == ("cpu", "vram", None)
    assert outcome["need"]["cpu_millicores"] == standard.cpu_millicores


def test_with_a_busy_gpu_a_stage_falls_back_only_after_waiting(service):
    _jobs, _plans, dsn = service
    seed_capacity(dsn, gpus=(gpu(0, 3 * GIB),))  # 2.4 GiB: one gpu stage at a time
    engine = build_engine(dsn, "dev-4")
    job = create(service, ["a", "b"])
    first = engine.acquire()
    assert first.placement == {"gpuDevice": 0, "fallback": None}
    assert engine.acquire() is None
    query = "SELECT wait_reason FROM jobs.work_units WHERE job_id = %s AND state = 'pending'"
    assert sql(dsn, query, (job["id"],)) == [("vram",)]
    sql(
        dsn,
        "UPDATE jobs.work_units SET waiting_since = now() - interval '121 seconds', "
        "revision = revision + 1 WHERE state = 'pending'",
    )
    ready_now(dsn)
    second = engine.acquire()
    assert second is not None and second.placement == {"gpuDevice": None, "fallback": "cpu"}


def test_a_fallback_still_obeys_the_cpu_budget(service):
    _jobs, _plans, dsn = service
    seed_capacity(dsn, cores=1)  # 680 millicores for non-interactive work
    # On GPU the stage needs little CPU (fits); on CPU it needs a standard 1000 (does not).
    governor = governor_with(
        dsn,
        lambda d: d["kinds"].update({"test.ok": dict(d["classes"]["gpu"], cpu_millicores=100)}),
    )
    create(service, ["a"])
    assert build_engine(dsn, "dev-5", governor=governor).acquire() is None
    assert sql(dsn, "SELECT wait_reason FROM jobs.work_units") == [("cpu",)]
    assert sql(dsn, "SELECT count(*) FROM jobs.job_events WHERE type = 'UnitFellBack'") == [(0,)]
