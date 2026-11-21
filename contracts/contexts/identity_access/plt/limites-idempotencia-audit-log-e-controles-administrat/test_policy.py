"""Conformance of the STORY-0051 policy to its integrated sources."""

import json
from pathlib import Path

import yaml

PACKAGE = Path(__file__).resolve().parent
ROOT = next(parent for parent in PACKAGE.parents if (parent / "GOVERNANCE.md").is_file())
POLICY = json.loads((PACKAGE / "policy.json").read_text(encoding="utf-8"))
API = yaml.safe_load((ROOT / POLICY["http"]["authority"]).read_text(encoding="utf-8"))
OPERATIONS = {
    operation["operationId"]: operation
    for path in API["paths"].values()
    for operation in path.values()
    if isinstance(operation, dict) and "operationId" in operation
}
SCHEMAS = API["components"]["schemas"]


def test_audit_append_only_digest_and_no_sampling() -> None:
    """Check the contract and SQL guard definition. Digest execution needs the ledger."""
    audit = POLICY["audit"]
    sql = (
        ROOT
        / "src/backend/dsgeorref/contexts/identity_access/adapters/local_identity"
        / "migrations/schema.sql"
    ).read_text(encoding="utf-8")
    assert audit["requirement"] == "REQ-AUD-001"
    assert audit["query_schema"] == "#/components/schemas/AuditEvent"
    assert {"auditId", "action", "resource", "occurredAt", "outcome"} <= set(
        SCHEMAS["AuditEvent"]["required"]
    )
    assert "BEFORE UPDATE OR DELETE ON identity.observations" in sql
    assert {"policy_version", "correlation_id"} <= set(sql.split())
    assert audit["append_only"] is True
    assert audit["sampling"] is False
    assert audit["integrity"] == "periodic_digest"
    assert audit["retention"] == "RetentionPolicy"
    assert "RetentionPolicy" in SCHEMAS


def test_req_auth_impl_007() -> None:
    throttling = POLICY["throttling"]
    upstream = json.loads((PACKAGE / throttling["policy"]).read_text(encoding="utf-8"))
    assert throttling["policy_version"] == upstream["version"]
    assert throttling["requirement"] == upstream["throttling"]["requirement"]
    assert upstream["throttling"]["eligible_states"] == ["open"]
    assert throttling["authority"] == "PostgreSQL"
    assert throttling["authority_unavailable"] == "deny"
    assert throttling["quantitative_evidence"] == "deferred"


def test_runtime_decision_10() -> None:
    runtime = POLICY["runtime"]
    assert runtime["requirement"] == "REQ-RUNTIME-010"
    assert runtime["readiness_schema"] == "#/components/schemas/ReadinessStatus"
    assert runtime["capability_schema"] == "#/components/schemas/Capability"
    assert {"ready", "checks"} <= set(SCHEMAS["ReadinessStatus"]["required"])
    assert {"available", "profileVersions"} <= set(SCHEMAS["Capability"]["required"])
    assert set(runtime["required_checks"]) == {
        "database",
        "broker",
        "roots",
        "migrations",
        "abi",
        "capabilities",
        "configuration",
    }
    assert runtime["unknown_required_check"] == "not_ready"
    assert runtime["unknown_capability"] == "unavailable"
    assert "dependency_unavailable" in OPERATIONS["get_admin_readiness"]["x-error-codes"]


def test_epic_011_politica() -> None:
    assert POLICY["story"] == "STORY-0051"
    assert POLICY["owner"] == "BC-002"
    assert POLICY["http"]["version"] == API["info"]["version"]
    for operation_id, permission in POLICY["http"]["operations"].items():
        assert OPERATIONS[operation_id]["x-required-permission"] == permission

    authorization = POLICY["authorization"]
    assert authorization["default"] == "deny"
    assert authorization["evaluation"] == "server-side"
    assert authorization["project_role_grants_instance_permission"] is False
    assert authorization["capability_grants_permission"] is False

    replay = POLICY["idempotency"]
    operation = OPERATIONS[replay["operation"]]
    assert operation["x-idempotency"] == "required"
    assert {"$ref": replay["header"]} in operation["parameters"]
    assert replay["authority"] == "PostgreSQL"
    assert replay["identity"] == ["operation", "principal", "key"]
    assert replay["matching_request"] == "existing_operation"
    assert replay["different_request"] == "conflict"
    assert replay["different_request"] in operation["x-error-codes"]
    assert replay["authority_unavailable"] == "deny"
    assert set(replay["commit_together"]) == {
        "idempotency_record",
        "drain_operation",
        "audit_event",
    }

    drain = POLICY["drain"]
    transitions = drain["transitions"]
    assert set(transitions) == set(SCHEMAS["DrainOperation"]["properties"]["state"]["enum"])
    assert drain["initial"] == "accepted"
    assert transitions == {
        "accepted": ["draining", "failed"],
        "draining": ["drained", "failed"],
        "drained": [],
        "failed": [],
    }
