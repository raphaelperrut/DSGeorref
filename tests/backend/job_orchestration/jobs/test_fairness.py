"""EPIC-019 Lote 2: fair admission (REQ-SCH-001, REQ-SCH-003, REQ-SCH-004, REQ-DIS-002).

Rules on their own, then on a real PostgreSQL: a project past its share yields to
another that waits, an aged stage is not starved by newer small ones, a kind that keeps
losing its leases is held back by the circuit breaker, and every rule is
work-conserving: with nobody waiting a job may use the whole machine.
"""

import time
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
from dsgeorref.contexts.job_orchestration.domain.jobs.fairness import (
    Candidate,
    Circuit,
    Contention,
    Waiting,
    arbitrate,
    circuit_open,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import (
    Capacity,
    Demand,
    ResourceProfile,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, Plan, UnitSpec

ACTOR = uuid.uuid4()
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
PROFILE = resource_profile()
STANDARD = PROFILE.classes["standard"]
# 4 cores minus headroom: 3200 millicores; 2720 for every class but interactive.
MACHINE = Capacity(NOW, Demand(64 * GIB, 3200, 100 * GIB, 0))
A, B = uuid.uuid4(), uuid.uuid4()


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def cpu(millicores):
    return Demand(cpu_millicores=millicores)


def who(project=A, job=None, resource_class="standard", since=None):
    return Candidate(uuid.uuid4(), job or project, project, resource_class, since)


def waiting(project=B, job=None, resource_class="standard", need=STANDARD, since=NOW, reason="cpu"):
    return Waiting(uuid.uuid4(), job or project, project, resource_class, need, since, reason)


NOTHING, CLOSED = Demand(), Circuit()


def view(total=NOTHING, project=None, job=None, rivals=(), circuit=CLOSED):
    project = total if project is None else project
    return Contention(total, project, project if job is None else job, tuple(rivals), circuit)


# Rules --------------------------------------------------------------------------------------


def test_the_repository_profile_declares_the_fairness_rules():
    fairness = PROFILE.fairness
    assert set(fairness.weights) == {"interactive", "standard", "batch", "gpu"}
    assert (
        fairness.weights["interactive"] > fairness.weights["standard"] > fairness.weights["batch"]
    )
    assert 0 < fairness.job_share <= 1 and 0 < fairness.project_share <= 1
    assert resource_document()["version"] == "1.4.0"


@pytest.mark.parametrize(
    "change",
    (
        lambda f: f["weights"].pop("batch"),
        lambda f: f["weights"].update(batch=0),
        lambda f: f.update(project_share=0),
        lambda f: f.update(job_share=1.5),
        lambda f: f.update(interactive_reserve_ratio=1),
        lambda f: f["circuit"].update(failures=0),
        lambda f: f.pop("aging_seconds"),
    ),
)
def test_untrusted_fairness_rules_are_refused(change):
    document = resource_document()
    change(document["fairness"])
    with pytest.raises(JobError):
        ResourceProfile.load(document)


def test_circuit_breaker_opens_on_lost_leases_and_then_lets_one_probe_through():
    fairness = PROFILE.fairness
    recent, old = NOW - timedelta(seconds=10), NOW - timedelta(seconds=121)
    assert not circuit_open(fairness, Circuit(2, recent), NOW)
    assert circuit_open(fairness, Circuit(3, recent), NOW)
    assert not circuit_open(fairness, Circuit(3, old, running=0), NOW)  # the probe
    assert circuit_open(fairness, Circuit(3, old, running=1), NOW)  # one probe at a time
    assert arbitrate(PROFILE, MACHINE, view(circuit=Circuit(3, recent)), STANDARD, who(), NOW) == (
        "circuit_open"
    )


def test_req_sch_003_a_project_past_its_share_yields_only_while_another_waits():
    held = cpu(1000) + STANDARD  # 2000 + 1000 > 0.6 x 3200
    asking = view(total=held, rivals=[waiting(project=B)])
    assert arbitrate(PROFILE, MACHINE, asking, cpu(1000), who(project=A), NOW) == "project_share"
    # Work-conserving: nobody waits, or the rival waits for something capacity cannot fix.
    alone = view(total=held)
    assert arbitrate(PROFILE, MACHINE, alone, cpu(500), who(project=A), NOW) is None
    stuck = view(total=held, rivals=[waiting(project=B, reason="circuit_open")])
    assert arbitrate(PROFILE, MACHINE, stuck, cpu(500), who(project=A), NOW) is None
    # A project with nothing running may always start, even past its share (2000 > 1920).
    other = view(total=cpu(500), project=Demand(), rivals=[waiting(project=A)])
    assert arbitrate(PROFILE, MACHINE, other, cpu(2000), who(project=B), NOW) is None


def test_req_sch_003_a_job_past_its_share_yields_to_a_sibling_job_of_its_project():
    mine, sibling = uuid.uuid4(), uuid.uuid4()
    held = cpu(1000)  # + 1000 > 0.36 x 3200, within the project share
    asking = view(total=held, rivals=[waiting(project=A, job=sibling)])
    assert arbitrate(PROFILE, MACHINE, asking, cpu(1000), who(project=A, job=mine), NOW) == (
        "job_share"
    )
    assert arbitrate(PROFILE, MACHINE, view(total=held), cpu(1000), who(job=mine), NOW) is None


def test_req_sch_001_the_interactive_reserve_is_out_of_reach_of_other_classes():
    full = view(total=cpu(2500))  # 2500 + 1000 > 3200: no class fits
    assert arbitrate(PROFILE, MACHINE, full, cpu(1000), who(), NOW) == "cpu"
    assert arbitrate(PROFILE, MACHINE, full, cpu(1000), who(resource_class="batch"), NOW) == "cpu"
    almost = view(total=cpu(2400))  # 2400 + 500 fits 3200, not the 2720 left to others
    assert arbitrate(PROFILE, MACHINE, almost, cpu(500), who(), NOW) == "interactive_reserve"
    interactive = who(resource_class="interactive")
    assert arbitrate(PROFILE, MACHINE, almost, cpu(500), interactive, NOW) is None
    # Interactive stages use no VRAM: none of it is held back for them.
    gpu = Capacity(NOW, Demand(64 * GIB, 3200, 100 * GIB, 10 * GIB))
    nearly = view(total=Demand(vram_bytes=9 * GIB))
    vram = Demand(vram_bytes=GIB)
    assert arbitrate(PROFILE, gpu, nearly, vram, who(resource_class="gpu"), NOW) is None


def aged(resource_class, need, seconds):
    return waiting(
        project=A, resource_class=resource_class, need=need, since=NOW - timedelta(seconds=seconds)
    )


def admits(rival, resource_class="standard", since=None):
    room = view(total=cpu(500), rivals=[rival])
    asking = who(resource_class=resource_class, since=since)
    return arbitrate(PROFILE, MACHINE, room, cpu(500), asking, NOW)


def test_req_sch_004_an_aged_stage_is_not_starved_by_newer_small_ones():
    # 500 + 500 fits, but 500 + 500 + 2000 does not: the newer stage leaves the room.
    assert admits(aged("batch", cpu(2000), 121)) == "aging"
    assert admits(aged("batch", cpu(2000), 100)) is None  # not old enough yet
    # The class weight speeds aging up: a standard stage is protected after 60 s.
    assert admits(aged("standard", cpu(2000), 61)) == "aging"
    # A stage that never fits alone is not guarded; interactive work is exempt.
    assert admits(aged("batch", cpu(9000), 999)) is None
    assert admits(aged("batch", cpu(2000), 121), resource_class="interactive") is None
    # The stage asking has waited longer itself (100 s x 2 > 121 s x 1): it goes first.
    assert admits(aged("batch", cpu(2000), 121), since=NOW - timedelta(seconds=100)) is None
    # A stage held back by its share does not ask for capacity: it protects nobody.
    held = Waiting(
        *[
            getattr(aged("batch", cpu(2000), 121), f)
            for f in ("unit_id", "job_id", "project_id", "resource_class", "demand", "since")
        ],
        "project_share",
    )
    assert admits(held) is None


# On PostgreSQL ------------------------------------------------------------------------------


def create(service, project, images, kind="test.ok", resource_class="standard"):
    jobs, plans, _dsn = service
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(kind, f"plan://{plan_id}/{image}", resource_class, item=image) for image in images
    )
    plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ACTOR, project, f"fair-{uuid.uuid4().hex}", plan_id, "direct")


def ready_now(dsn):
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() - interval '1 second', "
        "revision = revision + 1 WHERE state = 'pending'",
    )


def reasons(dsn, job):
    rows = sql(
        dsn,
        "SELECT wait_reason FROM jobs.work_units WHERE job_id = %s AND state = 'pending' "
        "ORDER BY position",
        (job["id"],),
    )
    return [row[0] for row in rows]


def test_req_sch_003_a_waiting_project_gets_the_room_another_frees(service):
    _jobs, _plans, dsn = service
    seed_capacity(dsn, cores=4)  # two standard stages at a time
    first = create(service, A, ["a1", "a2", "a3", "a4"])
    second = create(service, B, ["b1"])
    engine = build_engine(dsn, "fair-1")
    leases = [engine.acquire(), engine.acquire()]
    assert all(lease is not None for lease in leases)
    assert engine.acquire() is None  # both projects now wait: 3000 fits only into the reserve
    assert reasons(dsn, second) == ["interactive_reserve"]
    engine.succeed(leases[0], "artifacts://a1")
    ready_now(dsn)
    turn = engine.acquire()
    # The oldest job came first, but its project was past its share while B waited.
    assert turn is not None and turn.job_id == second["id"]
    assert set(reasons(dsn, first)) == {"project_share"}


def test_waiting_since_is_kept_across_deferrals_and_cleared_by_the_lease(service):
    _jobs, _plans, dsn = service
    seed_capacity(dsn, cores=2)  # one standard stage at a time
    job = create(service, A, ["a", "b"])
    engine = build_engine(dsn, "fair-2")
    first = engine.acquire()
    assert engine.acquire() is None
    query = "SELECT waiting_since FROM jobs.work_units WHERE job_id = %s AND state = 'pending'"
    (since,) = sql(dsn, query, (job["id"],))[0]
    assert since is not None
    ready_now(dsn)
    assert engine.acquire() is None
    assert sql(dsn, query, (job["id"],)) == [(since,)]
    engine.succeed(first, "artifacts://a")
    ready_now(dsn)
    second = engine.acquire()
    assert sql(
        dsn,
        "SELECT wait_reason, waiting_since FROM jobs.work_units WHERE id = %s",
        (second.unit_id,),
    ) == [(None, None)]
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(dsn, "UPDATE jobs.work_units SET wait_reason = 'cpu', revision = revision + 1")


def test_req_sch_004_an_aged_large_stage_is_admitted_before_newer_small_ones(service):
    _jobs, _plans, dsn = service
    seed_capacity(dsn, cores=4)
    document = resource_document()
    document["kinds"]["test.big"] = dict(document["classes"]["batch"], cpu_millicores=2000)
    governor = build_governor(dsn, ResourceProfile.load(document))
    engine = build_engine(dsn, "fair-3", governor=governor)
    running = create(service, A, ["r"])
    lease = engine.acquire()
    assert lease is not None and lease.job_id == running["id"]
    big = create(service, A, ["big"], kind="test.big", resource_class="batch")
    assert engine.acquire() is None  # 1000 + 2000 > 2720
    assert reasons(dsn, big) == ["interactive_reserve"]
    sql(
        dsn,
        "UPDATE jobs.work_units SET waiting_since = now() - interval '200 seconds', "
        "revision = revision + 1 WHERE job_id = %s",
        (big["id"],),
    )
    small = create(service, A, ["s"])
    ready_now(dsn)
    assert engine.acquire() is None  # the small one fits, but would starve the big one
    assert reasons(dsn, small) == ["aging"]
    engine.succeed(lease, "artifacts://r")
    ready_now(dsn)
    turn = engine.acquire()
    assert turn is not None and turn.job_id == big["id"]


def test_req_sch_001_a_kind_that_keeps_losing_its_leases_is_held_back(service):
    _jobs, _plans, dsn = service
    document = resource_document()
    document["fairness"]["circuit"]["cooldown_seconds"] = 1
    governor = build_governor(dsn, ResourceProfile.load(document))
    engine = build_engine(dsn, "fair-4", lease_seconds=1, governor=governor)
    create(service, A, ["c1", "c2", "c3", "c4"], kind="test.crash")
    assert all(engine.acquire() is not None for _ in range(3))
    time.sleep(1.2)
    assert engine.recover()["expired"] == 3  # what an OOM kill looks like
    ready_now(dsn)
    assert engine.acquire() is None
    assert sql(dsn, "SELECT DISTINCT wait_reason FROM jobs.work_units WHERE state = 'pending'") == [
        ("circuit_open",)
    ]
    other = create(service, A, ["ok"])
    probe = engine.acquire()
    assert probe is not None and probe.job_id == other["id"]  # other kinds are not affected
    time.sleep(1.1)  # cooldown over: one probe of the kind at a time
    ready_now(dsn)
    first = engine.acquire()
    assert first is not None
    assert engine.acquire() is None
    assert "circuit_open" in {
        row[0]
        for row in sql(dsn, "SELECT wait_reason FROM jobs.work_units WHERE state = 'pending'")
    }
