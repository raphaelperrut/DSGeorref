"""Reuse the BC-010 job fixtures (disposable PostgreSQL with schema jobs)."""

import importlib.util
import sys
from pathlib import Path

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
NAME = "job_fixtures"
if NAME not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        NAME, ROOT / "tests/backend/job_orchestration/jobs/conftest.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[NAME] = module
    spec.loader.exec_module(module)
fixtures = sys.modules[NAME]
database, jobs_db, service, engine = (
    fixtures.database,
    fixtures.jobs_db,
    fixtures.service,
    fixtures.engine,
)

import os  # noqa: E402

import pytest  # noqa: E402


def brokers():
    """In-memory transport always; the real RabbitMQ when CI provides it."""
    urls = ["memory://"]
    if os.environ.get("FOUNDATION_BROKER_URL"):
        urls.append(os.environ["FOUNDATION_BROKER_URL"])
    return urls


@pytest.fixture(params=brokers(), ids=lambda url: url.split(":")[0])
def broker_url(request):
    return request.param
