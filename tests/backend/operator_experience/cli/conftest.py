"""The development app and the BC-010 job fixtures, reused for the CLI (EPIC-020)."""

import importlib.util
import io
import os
import sys
import uuid
from pathlib import Path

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


http_fixtures = _load("job_http_fixtures", "tests/backend/job_orchestration/http/conftest.py")
database, world, development_env, api = (
    http_fixtures.database,
    http_fixtures.world,
    http_fixtures.development_env,
    http_fixtures.api,
)
key = http_fixtures.key


def token(api, who, scopes):
    """A personal access token of `who`, issued through the REST surface."""
    response = api.http.post(
        "/api/v1/auth/tokens",
        json={"name": f"cli-{uuid.uuid4().hex[:6]}", "scopes": scopes},
        headers=api.headers(who, key()),
    )
    assert response.status_code == 201, response.body
    return response.json()["data"]["token"]


class Result:
    def __init__(self, code, out, err):
        self.code, self.out, self.err = code, out, err

    def json(self):
        import json

        return json.loads(self.out)


@pytest.fixture
def cli(tmp_path):
    """Run `python -m dsgeorref` in process with a token and a private config home."""
    from dsgeorref.contexts.operator_experience.adapters.cli.main import main

    def run(*argv, token=None, plans=None, clock=None, **env):
        """`plans` stands in for the EPIC-029 ProcessingPlan authority; `clock` for time."""
        from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import (
            compose_development,
        )
        from dsgeorref.contexts.operator_experience.adapters.cli.session import Session

        environ = {**os.environ, "XDG_CONFIG_HOME": str(tmp_path / "config")}
        environ.pop("DSGEOREF_TOKEN", None)
        if token is not None:
            environ["DSGEOREF_TOKEN"] = token
        environ.update(env)

        def session(e):
            if plans is None:
                return Session(e)
            return Session(e, compose=lambda: compose_development(job_plans=plans))

        out, err = io.StringIO(), io.StringIO()
        code = main(list(argv), environ, out, err, session=session, clock=clock)
        return Result(code, out.getvalue(), err.getvalue())

    return run
