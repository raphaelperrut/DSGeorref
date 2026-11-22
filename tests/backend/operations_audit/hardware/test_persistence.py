"""STORY-0512: preflight evidence is recorded append-only in the BC-014 schema."""

import psycopg
import pytest
from dsgeorref.contexts.operations_audit.adapters.hardware.migration import migrate
from dsgeorref.contexts.operations_audit.adapters.hardware.postgres import PostgresSnapshotStore
from dsgeorref.contexts.operations_audit.adapters.hardware.runtime import (
    build_preflight,
    load_catalog,
)
from dsgeorref.contexts.operations_audit.application.hardware.preflight import Preflight
from fakes import gpu, snapshot


class Fixed:
    def __init__(self, host):
        self.host = host

    def capture(self):
        return self.host


def test_preflight_records_resources_and_decisions(operations):
    store = PostgresSnapshotStore(operations)
    preflight = Preflight(Fixed(snapshot()), load_catalog(), store)
    assert preflight.latest() is None
    first = preflight.run()
    assert first["ready"] is True and first["profilesVersion"] == "1.0.0"
    assert first["resources"]["gpu"] is None
    assert {p["profileId"]: p["available"] for p in first["profiles"]} == {
        "cpu-classic": True,
        "gpu-accelerated": False,
        "hybrid": False,
    }
    preflight.probe = Fixed(snapshot(gpu_state="present", gpus=[gpu()]))
    second = preflight.run()
    assert preflight.latest() == second != first
    with psycopg.connect(operations) as connection:
        assert connection.execute(
            "SELECT count(*) FROM operations.hardware_snapshots"
        ).fetchone() == (2,)


def test_baseline_failure_is_recorded_as_not_ready(operations):
    preflight = Preflight(
        Fixed(snapshot(cores=1)), load_catalog(), PostgresSnapshotStore(operations)
    )
    result = preflight.run()
    assert result["ready"] is False
    assert result["profiles"][0]["reasonCode"] == "insufficient_cores"


@pytest.mark.parametrize(
    "statement",
    (
        "UPDATE operations.hardware_snapshots SET baseline_available = NOT baseline_available",
        "DELETE FROM operations.hardware_snapshots",
    ),
)
def test_evidence_is_append_only(operations, statement):
    Preflight(Fixed(snapshot()), load_catalog(), PostgresSnapshotStore(operations)).run()
    with psycopg.connect(operations) as connection, pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(statement)


def test_schema_rejects_incomplete_evidence(operations):
    with psycopg.connect(operations) as connection, pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "INSERT INTO operations.hardware_snapshots "
            "(id, captured_at, profiles_version, resources, eligibility, baseline_available) "
            "VALUES (gen_random_uuid(), now(), '1.0.0', '{\"cpu\": {}}', '[]', true)"
        )


def test_runtime_fails_closed_on_configuration(operations, tmp_path):
    with pytest.raises(ValueError):
        build_preflight("host=127.0.0.1", {"workspace_objects": str(tmp_path)})
    with pytest.raises(ValueError):
        build_preflight(operations, {"workspace_objects": "relative/dir"})
    bad = tmp_path / "profiles.json"
    bad.write_text('{"version": "9.9.9"}', encoding="utf-8")
    with pytest.raises(ValueError):
        build_preflight(operations, {"workspace_objects": str(tmp_path)}, bad)
    runtime = build_preflight(
        operations, {"workspace_objects": str(tmp_path)}, gpu_command=("absent-nvidia-smi",)
    )
    assert runtime.run()["ready"] in {True, False}


def test_migration_round_trip(operations):
    dsn = operations.replace("postgresql://", "postgresql+psycopg://", 1)
    migrate(dsn, "downgrade")
    migrate(dsn, "upgrade")
    with psycopg.connect(operations) as connection:
        assert connection.execute(
            "SELECT version_num FROM operations.alembic_version"
        ).fetchone() == ("operations_hardware_v1",)
