"""Reuse the BC-002 + BC-003 service fixtures for the EPIC-041 offensive suite."""

import importlib.util
import sys
from pathlib import Path

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
NAME = "workspace_service_fixtures"
if NAME not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        NAME, ROOT / "tests/backend/project_workspace/services/conftest.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[NAME] = module
    spec.loader.exec_module(module)
fixtures = sys.modules[NAME]
database, world, development_env = fixtures.database, fixtures.world, fixtures.development_env
