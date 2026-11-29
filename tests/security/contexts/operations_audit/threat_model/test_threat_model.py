"""STORY-0244/0245 (#144, #164): threat model, network exposure and fail-closed matrix.

The threat model is a contract: every mitigated threat must point at tests that
exist, and every gap or deferral must point at the issue that owns it.
"""

import ast
import json
from functools import cache
from pathlib import Path

import pytest
import yaml
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.identity_access.domain.local_identity.web import WebPolicy
from dsgeorref.contexts.operations_audit.adapters.security.network_exposure import (
    Policy,
    findings,
    scan,
)

ROOT = next(path for path in Path(__file__).resolve().parents if (path / "GOVERNANCE.md").is_file())
CONTRACT = (
    ROOT
    / "contracts/contexts/operations_audit/sec/threat-model-validado-scanning-e-testes-ofensivos"
)
MODEL = json.loads((CONTRACT / "threat-model.json").read_text(encoding="utf-8"))
NETWORK = json.loads((CONTRACT / "network-exposure.json").read_text(encoding="utf-8"))
MATRIX = json.loads((CONTRACT / "fail-closed-matrix.json").read_text(encoding="utf-8"))
POLICY = Policy.load(NETWORK)
STRIDE = set("STRIDE")
# Requirements consolidated in #164 from the former slices #164, #165 and #166.
CONSOLIDATED = {
    *(f"REQ-AIE-{n:03d}" for n in range(1, 11)),
    *(f"REQ-AUTH-IMPL-{n:03d}" for n in range(1, 11)),
    "REQ-ARTLAYOUT-010",
    "REQ-EPIC-041",
    "REQ-FS-001",
    "REQ-SRC-002",
    "REQ-SRC-003",
}


@cache
def defined(path: str) -> frozenset[str]:
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return frozenset(
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    )


def resolves(evidence: str) -> bool:
    if evidence.startswith("workflow:"):
        path, _, step = evidence[len("workflow:") :].partition("::")
        workflow = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
        steps = [s.get("name") for job in workflow["jobs"].values() for s in job.get("steps", [])]
        return step in steps
    path, _, name = evidence.partition("::")
    return (ROOT / path).is_file() and name in defined(path)


def test_single_ingress_tls_private_service_ports():
    """REQ-NET-001: no manifest publishes private services; transport requires TLS."""
    assert scan(ROOT, NETWORK["manifests"], POLICY) == []
    cases = {
        "5432:5432": ["x:db:published_beyond_loopback"],
        "0.0.0.0:5672:5672": ["x:db:published_beyond_loopback"],
        "[::]:5432:5432": ["x:db:published_beyond_loopback"],
        "127.0.0.1:55432:5432": [],
        "[::1]:55432:5432": [],
    }
    for port, expected in cases.items():
        manifest = {"services": {"db": {"image": "postgis/postgis", "ports": [port]}}}
        assert findings(manifest, POLICY, "x") == expected, port
    long_form = {"services": {"db": {"ports": [{"target": 5432, "published": 5432}]}}}
    assert findings(long_form, POLICY, "x") == ["x:db:published_beyond_loopback"]
    assert findings({"services": {"db": {"network_mode": "host"}}}, POLICY, "x") == [
        "x:db:host_network"
    ]
    ingress = {"services": {"ingress": {"ports": ["443:443", "0.0.0.0:8443:8443"]}}}
    assert findings(ingress, POLICY, "x") == []
    plain = {"services": {"ingress": {"ports": ["80:80"]}}}
    assert findings(plain, POLICY, "x") == ["x:ingress:ingress_without_tls"]
    weird = {"services": {"ingress": {"ports": ["443:abc"]}}}
    assert findings(weird, POLICY, "x") == ["x:ingress:ingress_without_tls"]
    # Browser origins must be https; plaintext or credentialed origins fail closed.
    WebPolicy("https://dsgeorref.example")
    for origin in ("http://dsgeorref.example", "https://user:pw@dsgeorref.example", "https://x/a"):
        with pytest.raises(Denied):
            WebPolicy(origin)


def test_epic_041_ameacas():
    """Every threat is classified, controlled and backed by evidence or an owner issue."""
    boundaries = {item["id"] for item in MODEL["trust_boundaries"]}
    threats = MODEL["threats"]
    assert len({t["id"] for t in threats}) == len(threats)
    assert set().union(*(set(t["stride"]) for t in threats)) >= STRIDE
    assert set(MODEL["components"]) == {t["component"] for t in threats}
    for threat in threats:
        assert set(threat["stride"]) <= STRIDE and threat["boundary"] in boundaries, threat["id"]
        assert threat["threat"] and threat["control"], threat["id"]
        if threat["status"] in {"mitigated", "partial"}:
            assert threat["evidence"], threat["id"]
        else:
            assert threat["status"] in {"gap", "deferred"}, threat["id"]
            assert isinstance(threat["follow_up"], int), threat["id"]
        unresolved = [item for item in threat["evidence"] if not resolves(item)]
        assert unresolved == [], (threat["id"], unresolved)
    gaps = {t["id"]: t["follow_up"] for t in threats if t["status"] == "gap"}
    # Gaps are scheduled inside this epic: controls (#146), offensive (#147), detection (#148).
    assert set(gaps.values()) <= {146, 147, 148}


def test_epic_041_matriz_fail_closed():
    """#164: each consolidated requirement resolves to tests, or names its owner issue."""
    requirements = MATRIX["requirements"]
    assert set(requirements) == CONSOLIDATED
    for requirement, row in requirements.items():
        assert row["status"] in {"runtime", "contract", "partial", "deferred"}, requirement
        if row["status"] == "deferred":
            assert row["evidence"] == [] and isinstance(row["follow_up"], int), requirement
            continue
        assert row["evidence"], requirement
        assert all(resolves(item) for item in row["evidence"]), requirement
        if row["status"] == "contract":
            assert isinstance(row["runtime_owner"], int), requirement
        if row["status"] == "partial":
            assert isinstance(row["follow_up"], int), requirement
