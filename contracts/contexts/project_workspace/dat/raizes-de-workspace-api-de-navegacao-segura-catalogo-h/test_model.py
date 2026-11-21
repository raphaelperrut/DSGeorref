"""Conformance of the STORY-0056 data model to the DDL and the frozen HTTP contract."""

import json
import re
from pathlib import Path

import yaml

PACKAGE = Path(__file__).resolve().parent
ROOT = next(parent for parent in PACKAGE.parents if (parent / "GOVERNANCE.md").is_file())
MODEL = json.loads((PACKAGE / "model.json").read_text(encoding="utf-8"))
VERSIONS = (
    ROOT / "src/backend/dsgeorref/contexts/project_workspace/adapters/catalog/migrations/versions"
)
DDL = "\n".join(
    path.read_text(encoding="utf-8")
    for path in sorted(VERSIONS.iterdir())
    if path.suffix in {".sql", ".py"}
)
API = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
OPERATIONS = {
    operation["operationId"]: operation
    for path in API["paths"].values()
    for operation in path.values()
    if isinstance(operation, dict) and "operationId" in operation
}
TABLES = re.findall(r"CREATE TABLE (\w+)\.(\w+) \(", DDL)


def table_body(name: str) -> str:
    match = re.search(rf"CREATE TABLE workspace\.{name} \((.*?)\n\s*\)", DDL, re.S)
    assert match, name
    return match.group(1)


def test_req_dbschema_001() -> None:
    """Physical schema and ownership are explicit and match the DDL one to one."""
    schema = MODEL["schema"]
    assert schema["name"] == "workspace" and schema["owner"] == MODEL["owner"] == "BC-003"
    assert {owner for owner, _ in TABLES} == {"workspace"}
    assert {name for _, name in TABLES} == set(schema["tables"])
    assert all(row["owner"] == "BC-003" for row in schema["tables"].values())
    assert schema["cross_context_foreign_keys"] is False
    references = set(re.findall(r"REFERENCES (\w+)\.", DDL))
    assert references == {"workspace"}


def test_req_dbschema_005() -> None:
    """Geometry needs an SRID; this version persists none, and none may appear untyped."""
    geometry = MODEL["geometry"]
    assert (
        geometry["srid_required"] is True and geometry["axis_order"] == "normalized_at_boundaries"
    )
    declared = re.findall(r"geometry\s*\(([^)]*)\)", DDL, re.I)
    assert len(declared) == len(geometry["columns_in_this_version"]) == 0
    assert not re.search(r"\bgeometry\b(?!\s*\()", DDL, re.I)


def test_req_dbschema_007() -> None:
    """JSONB only where the model allows it, each with its version column."""
    found = {
        f"{name}.{column}"
        for _, name in TABLES
        for column in re.findall(r"(\w+) jsonb", table_body(name))
    }
    allowed = MODEL["jsonb"]["allowed"]
    assert found == set(allowed)
    for qualified, rule in allowed.items():
        table = qualified.split(".")[0]
        assert re.search(rf"\b{rule['version_column']} text NOT NULL", table_body(table))


def test_req_dbschema_008() -> None:
    """Typed states match the DDL checks, the guards and the HTTP Asset enum."""
    asset = MODEL["states"]["asset"]
    http_states = API["components"]["schemas"]["Asset"]["properties"]["state"]["enum"]
    assert set(asset["transitions"]) == set(http_states)
    assert "state IN ('ingesting','ready','rejected')" in table_body("assets")
    assert "state IN ('staging','published','failed')" in table_body("artifact_sets")
    assert set(MODEL["states"]["artifact_set"]["transitions"]["staging"]) == {"published", "failed"}
    for guard in ("guard_asset", "guard_artifact_set", "guard_artifact_item", "guard_lineage"):
        assert f"FUNCTION workspace.{guard}()" in DDL


def test_epic_012_contrato() -> None:
    """Errors map to published codes; identifiers and path rules are declared."""
    codes = set()
    for operation in (
        "get_workspace_roots",
        "get_workspace_entries",
        "post_projects_projectid_assets",
        "get_assets_assetid",
    ):
        codes |= set(OPERATIONS[operation]["x-error-codes"])
    assert set(MODEL["errors"]["mapping"].values()) <= codes
    assert MODEL["identifiers"]["entity"] == "uuid7"
    assert MODEL["identifiers"]["object_locator"].startswith("objects/")
    assert set(MODEL["paths"]["deny"]) >= {"absolute", "dot_dot", "symlink_component"}
    entry = API["components"]["schemas"]["WorkspaceEntry"]["properties"]
    assert entry["entryId"]["type"] == "string" and "path" not in entry
