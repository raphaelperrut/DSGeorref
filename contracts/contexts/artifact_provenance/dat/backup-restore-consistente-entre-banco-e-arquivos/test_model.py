"""Conformance of the STORY-0062 backup model to the DDL, ADRs and the frozen HTTP contract."""

import json
import re
from pathlib import Path

import yaml

PACKAGE = Path(__file__).resolve().parent
ROOT = next(parent for parent in PACKAGE.parents if (parent / "GOVERNANCE.md").is_file())
MODEL = json.loads((PACKAGE / "model.json").read_text(encoding="utf-8"))
VERSIONS = (
    ROOT / "src/backend/dsgeorref/contexts/artifact_provenance/adapters/backup/migrations/versions"
)
DDL = "\n".join(
    p.read_text(encoding="utf-8") for p in sorted(VERSIONS.iterdir()) if p.suffix in {".sql", ".py"}
)
API = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
SCHEMAS = API["components"]["schemas"]
OPERATIONS = {
    operation["operationId"]: operation
    for path in API["paths"].values()
    for operation in path.values()
    if isinstance(operation, dict) and "operationId" in operation
}
TABLES = re.findall(r"CREATE TABLE (\w+)\.(\w+) \(", DDL)
ADR_026 = next((ROOT / "docs/02-architecture/adrs").glob("ADR-026-*.md")).read_text(
    encoding="utf-8"
)


def test_req_dbschema_001() -> None:
    schema = MODEL["schema"]
    assert schema["name"] == "provenance" and schema["owner"] == MODEL["owner"] == "BC-013"
    assert {owner for owner, _ in TABLES} == {"provenance"}
    assert {name for _, name in TABLES} == set(schema["tables"])
    assert set(re.findall(r"REFERENCES (\w+)\.", DDL)) == {"provenance"}
    assert schema["cross_context_foreign_keys"] is False


def test_req_dbschema_0010() -> None:
    """Migrations follow ADR-026: versioned, reversible only when empty, heads recorded."""
    assert "expand-migrate-contract" in ADR_026
    compatibility = MODEL["compatibility"]
    assert compatibility["requirement"] == "REQ-DBSCHEMA-010"
    assert set(compatibility["schemas"]) == {"identity", "workspace", "provenance", "jobs"}
    assert "schema_heads" in MODEL["backup"]["manifest"]["required"]
    assert "schema_head_unknown" in MODEL["restore_validation"]["findings"]
    assert re.search(r'^revision = "provenance_backup_v1"$', DDL, re.M)
    assert "populated provenance requires coordinated restore" in DDL
    assert MODEL["schema"]["migration_version_table"] == "provenance.alembic_version"


def test_runtime_decision_5() -> None:
    """The backup surface is versioned and testable: OpenAPI ops, permissions, idempotency."""
    runtime = MODEL["runtime"]
    assert runtime["requirement"] == "REQ-RUNTIME-005"
    for operation, permission in runtime["permissions"].items():
        assert OPERATIONS[operation]["x-required-permission"] == permission
        assert OPERATIONS[operation]["x-idempotency"] == "required"
    assert MODEL["version"] == "1.1.0"


def test_epic_013_contrato() -> None:
    backup, validation = MODEL["backup"], MODEL["restore_validation"]
    assert set(backup["states"]["transitions"]) == set(
        SCHEMAS["BackupSet"]["properties"]["state"]["enum"]
    )
    assert set(validation["states"]["transitions"]) == set(
        SCHEMAS["RestoreValidation"]["properties"]["state"]["enum"]
    )
    assert "state IN ('queued','running','complete','failed')" in DDL
    assert "state IN ('queued','running','passed','failed')" in DDL
    assert set(backup["classes"]) == {"database", "workspace_objects"}
    assert "ARRAY['database','workspace_objects']" in DDL
    codes = set(OPERATIONS["post_admin_backups"]["x-error-codes"])
    assert set(MODEL["errors"]["mapping"].values()) <= codes
    assert MODEL["retention"]["requirement"] == "REQ-PRV-001"
    assert MODEL["readiness"]["requirement"] == "REQ-EPIC-039"
