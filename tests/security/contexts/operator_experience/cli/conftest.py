"""The CLI fixtures of tests/backend/operator_experience/cli, reused (EPIC-020 Lote 3)."""

import importlib.util
import sys
from pathlib import Path

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
spec = importlib.util.spec_from_file_location(
    "cli_fixtures", ROOT / "tests/backend/operator_experience/cli/conftest.py"
)
assert spec is not None and spec.loader is not None
cli_fixtures = importlib.util.module_from_spec(spec)
sys.modules["cli_fixtures"] = cli_fixtures
spec.loader.exec_module(cli_fixtures)
database, world, development_env, api, cli = (
    cli_fixtures.database,
    cli_fixtures.world,
    cli_fixtures.development_env,
    cli_fixtures.api,
    cli_fixtures.cli,
)
token = cli_fixtures.token
