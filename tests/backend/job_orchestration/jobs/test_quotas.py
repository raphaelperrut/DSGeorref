"""EPIC-068 Lote 3 (#232): project quotas set by an administrator (REQ-SCH-004).

A quota narrows the project share (never above the global one) and caps the project's
concurrent non-interactive stages. Every change is appended to an audit the database keeps
append-only. The admission effect on PostgreSQL is in test_scheduling_canonical.py.
"""

import uuid
from datetime import UTC, datetime

import psycopg
import pytest
from conftest import GIB
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_quotas,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.fairness import (
    Candidate,
    Contention,
    Quota,
    Waiting,
    arbitrate,
    contained,
    project_share_of,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import Capacity, Demand
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

ADMIN, OTHER = uuid.uuid4(), uuid.uuid4()
PROJECT, RIVAL = uuid.uuid4(), uuid.uuid4()
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
PROFILE = resource_profile()
STANDARD = PROFILE.classes["standard"]
MACHINE = Capacity(NOW, Demand(64 * GIB, 16000, 100 * GIB, 0))


def key():
    return f"quota-{uuid.uuid4().hex}"


def rejected(code, call, *args):
    with pytest.raises(JobError) as error:
        call(*args)
    assert error.value.code == code


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def who(resource_class="standard"):
    return Candidate(uuid.uuid4(), uuid.uuid4(), PROJECT, resource_class, None)


# Rules --------------------------------------------------------------------------------------


def test_a_quota_only_narrows_the_global_share():
    fairness = PROFILE.fairness
    assert project_share_of(fairness, Quota()) == fairness.project_share
    assert project_share_of(fairness, Quota(share=0.25)) == 0.25
    assert project_share_of(fairness, Quota(share=0.9)) == fairness.project_share


def test_the_stage_quota_contains_the_project_even_with_nobody_waiting():
    full = Contention(Demand(), STANDARD, Demand(), quota=Quota(max_stages=2), project_stages=2)
    assert contained(full)
    assert arbitrate(PROFILE, MACHINE, full, STANDARD, who(), NOW) == "project_quota"
    room = Contention(Demand(), STANDARD, Demand(), quota=Quota(max_stages=2), project_stages=1)
    assert arbitrate(PROFILE, MACHINE, room, STANDARD, who(), NOW) is None
    interactive = PROFILE.classes["interactive"]
    assert arbitrate(PROFILE, MACHINE, full, interactive, who("interactive"), NOW) is None
    assert not contained(Contention(Demand(), Demand(), Demand(), project_stages=50))


def test_a_share_quota_holds_the_project_back_sooner_under_contention():
    held = Demand(16 * GIB, 4000, 0, 0)  # a quarter of the machine's cpu already
    rival = Waiting(uuid.uuid4(), uuid.uuid4(), RIVAL, "standard", STANDARD, NOW, "cpu")
    plain = Contention(held, held, Demand(), (rival,))
    capped = Contention(held, held, Demand(), (rival,), quota=Quota(share=0.25))
    assert arbitrate(PROFILE, MACHINE, plain, STANDARD, who(), NOW) is None
    assert arbitrate(PROFILE, MACHINE, capped, STANDARD, who(), NOW) == "project_share"
    alone = Contention(held, held, Demand(), quota=Quota(share=0.25))
    assert arbitrate(PROFILE, MACHINE, alone, STANDARD, who(), NOW) is None  # work-conserving


def test_the_job_share_scales_with_the_project_quota():
    # Quota 0.4 of the machine's cpu (6400 millicores): a job may hold 0.4 x 0.6 of it
    # (3840) while a sibling job of the project waits, instead of the global 0.36 (5760).
    held = Demand(0, 3000, 0, 0)
    sibling = Waiting(uuid.uuid4(), uuid.uuid4(), PROJECT, "standard", STANDARD, NOW, "cpu")
    plain = Contention(held, held, held, (sibling,))
    capped = Contention(held, held, held, (sibling,), quota=Quota(share=0.4))
    assert arbitrate(PROFILE, MACHINE, plain, STANDARD, who(), NOW) is None
    assert arbitrate(PROFILE, MACHINE, capped, STANDARD, who(), NOW) == "job_share"


# On PostgreSQL ------------------------------------------------------------------------------


@pytest.fixture
def quotas(jobs_db):
    """The service and a project of this test alone: the database outlives one test."""
    return build_quotas(jobs_db), jobs_db, uuid.uuid4()


def test_a_project_without_quota_follows_the_global_policy(quotas):
    service, _dsn, project = quotas
    shown = service.get(project)
    assert (shown["share"], shown["max_stages"], shown["revision"]) == (None, None, 0)
    assert shown["changes"] == [] and shown["updated_at"] is None
    assert shown["global_share"] == PROFILE.fairness.project_share


def test_every_change_is_audited_and_the_audit_is_append_only(quotas):
    service, dsn, project = quotas
    service.set(ADMIN, project, 0.3, None, key())
    service.set(ADMIN, project, 0.3, 4, key())
    shown = service.set(OTHER, project, None, None, key())  # back to the global policy
    assert (shown["share"], shown["max_stages"], shown["revision"]) == (None, None, 3)
    history = [
        (c["revision"], c["share_from"], c["share_to"], c["max_stages_from"], c["max_stages_to"])
        for c in shown["changes"]
    ]
    assert [
        (r, *(None if v is None else float(v) for v in rest[:2]), *rest[2:]) for r, *rest in history
    ] == [
        (3, 0.3, None, 4, None),
        (2, 0.3, 0.3, None, 4),
        (1, None, 0.3, None, None),
    ]
    assert [c["actor"] for c in shown["changes"]] == [OTHER, ADMIN, ADMIN]
    for statement in (
        "UPDATE jobs.project_quota_changes SET share_to = 1",
        "DELETE FROM jobs.project_quota_changes",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            sql(dsn, statement)


@pytest.mark.parametrize(
    ("share", "max_stages"),
    [
        (0, None),
        (-0.1, None),
        (0.61, None),
        (True, None),
        ("0.3", None),
        (None, 0),
        (None, 1025),
        (None, True),
        (None, 2.0),
    ],
)
def test_invalid_limits_are_refused(quotas, share, max_stages):
    service, _dsn, project = quotas
    rejected("invalid_input", service.set, ADMIN, project, share, max_stages, key())
    assert service.get(project)["revision"] == 0


def test_setting_the_limits_a_project_already_has_is_a_conflict(quotas):
    service, _dsn, project = quotas
    rejected("transition_not_allowed", service.set, ADMIN, project, None, None, key())
    service.set(ADMIN, project, 0.5, 3, key())
    rejected("transition_not_allowed", service.set, ADMIN, project, 0.5, 3, key())
    assert service.get(project)["revision"] == 1


def test_a_repeated_request_replays_and_another_body_conflicts(quotas):
    service, _dsn, project = quotas
    same = key()
    first = service.set(ADMIN, project, None, 2, same)
    again = service.set(ADMIN, project, None, 2, same)
    assert first == again and again["revision"] == 1
    rejected("duplicate", service.set, ADMIN, project, None, 3, same)
    rejected("invalid_input", service.set, ADMIN, project, None, 3, "short")


def test_quotas_are_kept_per_project(quotas):
    service, _dsn, project = quotas
    service.set(ADMIN, project, None, 1, key())
    assert service.get(uuid.uuid4())["max_stages"] is None
    assert service.get(project)["max_stages"] == 1
