"""BC-002 + BC-003 development app with the BC-010 REST of jobs (EPIC-017)."""

import importlib.util
import json
import sys
import uuid
from pathlib import Path

import psycopg
import pytest

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)


def _load(name, relative):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / relative)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


workspace = _load(
    "workspace_service_fixtures", "tests/backend/project_workspace/services/conftest.py"
)
database, world, development_env = workspace.database, workspace.world, workspace.development_env
AsgiClient = _load(
    "administration_asgi", "tests/backend/identity_access/administration/test_administration.py"
).AsgiClient
jobs_fixtures = _load("job_fixtures", "tests/backend/job_orchestration/jobs/conftest.py")
Plans = jobs_fixtures.Plans

JOBS = (
    "TRUNCATE jobs.requests, jobs.outbox, jobs.job_events, jobs.scheduler_decisions, "
    "jobs.checkpoint_decisions, jobs.checkpoint_releases, jobs.checkpoints, jobs.items, "
    "jobs.attempts, jobs.work_units, jobs.jobs"
)


class Api:
    """The development app, one session per account of the world."""

    def __init__(self, env, plans):
        from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import (
            create_development_app,
        )

        self.env, self.plans = env, plans
        self.http = AsgiClient(create_development_app(job_plans=plans))

    def headers(self, who=None, key=None, *, browser=True):
        out = {}
        if who is not None:
            issued = self.env.sessions[who]
            out["Cookie"] = f"dsgeorref_session={issued.secret}"
            if browser:
                out |= {
                    "Origin": "https://localhost",
                    "Sec-Fetch-Site": "same-origin",
                    "X-CSRF-Token": issued.csrf,
                }
        if key is not None:
            out["Idempotency-Key"] = key
        return out

    def project(self, **roles):
        """A project created by the administrator (its owner) with the given members."""
        response = self.http.post(
            "/api/v1/projects",
            json={"name": f"Jobs {uuid.uuid4().hex[:6]}"},
            headers=self.headers("admin", key()),
        )
        assert response.status_code == 201, response.body
        project = uuid.UUID(response.json()["data"]["projectId"])
        for who, role in roles.items():
            self.env.member(project, who, role)
        return project

    def create(self, who, project, units=1, *, idempotency=None, mode="direct", plan=None):
        plan = plan or self.plans.add(project, units)
        return self.http.post(
            f"/api/v1/projects/{project}/jobs",
            json={"planId": str(plan), "executionMode": mode},
            headers=self.headers(who, idempotency or key()),
        )


def key():
    return f"jobs-{uuid.uuid4().hex}"


@pytest.fixture
def api(development_env):
    from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate

    env = development_env
    migrate(env.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    with psycopg.connect(env.dsn) as connection:
        connection.execute(JOBS)
    jobs_fixtures.seed_capacity(env.dsn)
    return Api(env, Plans())


# Shortened stream profiles, through a copy of the rest-sse contract.
FAST = {"poll_interval_seconds": 0.05, "heartbeat_seconds": 0.2, "max_duration_seconds": 2}
# One read per stream every 0.5 s, like production at a shorter scale.
STEADY = {"poll_interval_seconds": 0.5, "heartbeat_seconds": 0.5, "max_duration_seconds": 3}


def shortened(api, monkeypatch, tmp_path, profile):
    from dsgeorref.contexts.job_orchestration.adapters.http import runtime

    contract = json.loads(runtime.SURFACE.read_text(encoding="utf-8"))
    contract["sse"].update(profile)
    path = tmp_path / "rest-sse.json"
    path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setattr(runtime, "SURFACE", path)
    return Api(api.env, api.plans)


@pytest.fixture
def fast(api, monkeypatch, tmp_path):
    return shortened(api, monkeypatch, tmp_path, FAST)


@pytest.fixture
def steady(api, monkeypatch, tmp_path):
    return shortened(api, monkeypatch, tmp_path, STEADY)
