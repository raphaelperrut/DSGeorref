"""EPIC-067 Lote 3 (#231): a storm of cancellations and pauses on supervised stages.

On the ladder 40/100/300 (REQ-BEX-010), three workers run a batch of two-stage images
in supervised child processes while images are cancelled, paused and resumed at random.
In the end every image ended, the cancelled ones and only they are cancelled, the
invariants hold (no stage started after its image's pause), the registry is empty and
no stage process is left (REQ-BEX-003, REQ-BEX-007, REQ-WORKER-004).
"""

import random
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest
from conftest import ACTOR, PROJECT, key, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.invariants import Invariants
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.registry import Registry
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine
from dsgeorref.contexts.job_orchestration.adapters.jobs.supervisor import ProcessSupervisor
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Runner
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    JOB_TERMINAL,
    JobError,
    Plan,
    UnitSpec,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.supervision import SupervisionProfile

sys.path.insert(0, str(Path(__file__).parent))
import supervised_handlers as handlers

KIND = "classic.match"
WORKERS = 3
PROFILE = {
    "heartbeat_seconds": 1,
    "memory_sample_seconds": 1,
    "process_defaults": {"wall_clock_seconds": 60, "grace_seconds": 1},
    "kinds": {KIND: {"mode": "process"}},
}


def two_stage_batch(plans, images):
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(KIND, f"plan://{plan_id}/{image}/{stage}", "standard", item=f"img-{image}")
        for image in range(images)
        for stage in range(2)
    )
    plans.known[(PROJECT, plan_id)] = Plan(plan_id, "1.0.0", units)
    return plan_id


def stage_processes():
    found = []
    for stat in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if b"spawn_main" in stat.read_bytes():
                found.append(stat.parent.name)
        except OSError:
            continue
    return found


def resume_all(jobs, job, paused):
    """Resume what the storm paused. An image whose last stage was already running when it
    was paused may have ended since: ending lifts the pause, so there is nothing to resume."""
    for still in list(paused):
        try:
            jobs.resume_item(ACTOR, job["id"], still, key("resume"))
        except JobError as error:
            assert error.code == "transition_not_allowed", error.code
        paused.discard(still)


@pytest.mark.scale
@pytest.mark.parametrize("images", [40, 100, 300])
def test_epic_067_escala_cancel_and_pause_storm(service, tmp_path, images):
    jobs, plans, dsn = service
    before = set(stage_processes())
    job = jobs.create(ACTOR, PROJECT, key("storm"), two_stage_batch(plans, images), "direct")
    ids = [row[0] for row in sql(dsn, "SELECT id FROM jobs.items ORDER BY position")]
    registry = Registry(tmp_path / "registry")
    supervisor = ProcessSupervisor(SupervisionProfile.load(PROFILE), registry)
    stop = threading.Event()

    def work(name):
        runner = Runner(build_engine(dsn, name), {KIND: handlers.brief}, supervisor)
        while not stop.is_set():
            if not runner.run_once():
                time.sleep(0.05)

    threads = [threading.Thread(target=work, args=(f"storm-{n}",)) for n in range(WORKERS)]
    for thread in threads:
        thread.start()
    rng, cancelled, paused = random.Random(images), set(), set()
    try:
        deadline = time.monotonic() + 30 + images
        while time.monotonic() < deadline and jobs.get(job["id"])["state"] not in JOB_TERMINAL:
            target = rng.choice(ids)
            action = rng.choices(["cancel", "pause", "resume"], [1, 3, 3])[0]
            command = {
                "cancel": jobs.cancel_item,
                "pause": jobs.pause_item,
                "resume": jobs.resume_item,
            }[action]
            try:
                command(ACTOR, job["id"], target, key(action))
            except JobError as error:
                assert error.code == "transition_not_allowed", error.code
            else:
                {"cancel": cancelled.add, "pause": paused.add, "resume": paused.discard}[action](
                    target
                )
                if action == "cancel":
                    paused.discard(target)
            if rng.random() < 0.3:
                resume_all(jobs, job, paused)  # let the batch drain now and then
            time.sleep(0.02)
        resume_all(jobs, job, paused)
        while time.monotonic() < deadline and jobs.get(job["id"])["state"] not in JOB_TERMINAL:
            time.sleep(0.2)
    finally:
        stop.set()
        for thread in threads:
            thread.join(60)
    assert jobs.get(job["id"])["state"] in JOB_TERMINAL
    states = dict(sql(dsn, "SELECT id, state FROM jobs.items"))
    assert all(state in {"succeeded", "cancelled"} for state in states.values())
    outcomes = sorted(states.values())
    print(
        f"{images} images: {outcomes.count('succeeded')} succeeded, "
        f"{outcomes.count('cancelled')} cancelled"
    )
    assert "succeeded" in outcomes and "cancelled" in outcomes  # both paths ran
    # Only images whose cancellation was requested end cancelled.
    assert {item for item, state in states.items() if state == "cancelled"} <= cancelled
    assert sql(dsn, "SELECT count(*) FROM jobs.items WHERE paused_at IS NOT NULL") == [(0,)]
    report = Invariants(PostgresJobsUnitOfWork(dsn), max_attempts=3).run()
    assert report["ok"], {k: v for k, v in report["checks"].items() if v["violations"]}
    assert list(registry.directory.glob("*.json")) == []
    time.sleep(0.5)
    assert set(stage_processes()) <= before  # no stage process outlived its stage
