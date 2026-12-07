"""BC-002 + BC-003 development app with BC-004 ProcessingPlans and BC-010 jobs planning
from them (EPIC-029 Lote 4)."""

import importlib.util
import sys
import uuid
from pathlib import Path

import psycopg
import pytest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())


def _load(name, relative):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / relative)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


jobs_http = _load("jobs_http_fixtures", "tests/backend/job_orchestration/http/conftest.py")
database, world, development_env = jobs_http.database, jobs_http.world, jobs_http.development_env
PLANNING = "TRUNCATE planning.requests, planning.processing_plans"


class Api(jobs_http.Api):
    def asset(self, project):
        """The world's one image registered in the project; returns its asset id."""
        root = self.env.root_id
        folder = self.http.get(
            f"/api/v1/workspace/entries?rootId={root}", headers=self.headers("admin")
        ).json()["items"][0]
        files = self.http.get(
            f"/api/v1/workspace/entries?rootId={root}&parentId={folder['entryId']}",
            headers=self.headers("admin"),
        ).json()["items"]
        response = self.http.post(
            f"/api/v1/projects/{project}/assets",
            json={"workspaceEntryId": files[0]["entryId"]},
            headers=self.headers("admin", key()),
        )
        assert response.status_code == 201, response.body
        return response.json()["data"]["assetId"]

    def plan(self, who, project, body, idempotency=None):
        return self.http.post(
            f"/api/v1/projects/{project}/processing-plans",
            json=body,
            headers=self.headers(who, idempotency or key()),
        )


def key():
    return f"plans-{uuid.uuid4().hex}"


@pytest.fixture
def api(development_env):
    from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate as jobs
    from dsgeorref.contexts.processing_plan.adapters.api.migration import migrate as planning

    env = development_env
    for migrate in (jobs, planning):
        migrate(env.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    with psycopg.connect(env.dsn) as connection:
        connection.execute(jobs_http.JOBS)
        connection.execute(PLANNING)
    jobs_http.jobs_fixtures.seed_capacity(env.dsn)
    return Api(env, None)  # no plan authority given: the jobs plan from BC-004
