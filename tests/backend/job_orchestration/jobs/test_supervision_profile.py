"""EPIC-067 Lote 1: the supervision profile is strict, and the heartbeat fits the lease."""

import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_supervisor
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from dsgeorref.contexts.job_orchestration.domain.jobs.supervision import (
    StageLimits,
    SupervisionProfile,
)


def document(**kinds):
    return {
        "heartbeat_seconds": 5,
        "memory_sample_seconds": 1,
        "process_defaults": {"wall_clock_seconds": 3600, "grace_seconds": 10},
        "kinds": kinds,
    }


def test_process_kinds_take_the_defaults_they_omit():
    profile = SupervisionProfile.load(
        document(
            **{
                "geo.match": {"mode": "process", "grace_seconds": 3},
                "light.kind": {"mode": "in_process"},
            }
        )
    )
    assert profile.limits("geo.match") == StageLimits(3600, 3)
    assert profile.limits("light.kind") is None and profile.limits("unknown") is None


@pytest.mark.parametrize(
    "bad",
    [
        document(k={"mode": "thread"}),
        document(k={"mode": "process", "wall_clock_seconds": 0}),
        document(k={"mode": "process", "grace_seconds": True}),
        document(k={"mode": "process", "memory": 1}),
        document(k={"mode": "in_process", "grace_seconds": 5}),  # would be silently ignored
        document(k="process"),
        {**document(), "heartbeat_seconds": 0},
        {"heartbeat_seconds": 5, "kinds": {}},
        {**document(), "memory_sample_seconds": 1.5},
    ],
)
def test_malformed_profiles_fail_closed(bad):
    with pytest.raises(JobError) as error:
        SupervisionProfile.load(bad)
    assert error.value.code == "invalid_input"


def test_heartbeat_must_renew_the_lease_twice(tmp_path):
    profile = SupervisionProfile.load(document(k={"mode": "process"}))
    assert build_supervisor(10, profile, tmp_path / "registry").supervises("k")
    with pytest.raises(ValueError):
        build_supervisor(9, profile, tmp_path / "registry")
    # Without supervised kinds the heartbeat is never used, so short leases stay valid.
    assert not build_supervisor(1, SupervisionProfile.load(document())).supervises("k")


def test_supervised_kinds_need_the_registry(monkeypatch):
    monkeypatch.delenv("DSGEOREF_SUPERVISION_DIR", raising=False)
    with pytest.raises(ValueError):
        build_supervisor(60, SupervisionProfile.load(document(k={"mode": "process"})))
