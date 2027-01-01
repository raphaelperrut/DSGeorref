"""STORY-0089 (#201): the REST/SSE contract of jobs agrees with OpenAPI 2.35.0 and BC-002."""

import copy
import csv
import json
from pathlib import Path

import pytest
import yaml
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.identity_access.domain.local_identity.policy import PUBLIC_ACTIONS
from dsgeorref.contexts.job_orchestration.adapters.http import runtime
from dsgeorref.contexts.job_orchestration.adapters.lots.http import ERRORS as LOT_ERRORS
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "contracts/http/OPERATION_CATALOG.json").read_text(encoding="utf-8"))
ACCESS = json.loads(runtime.ACCESS.read_text(encoding="utf-8"))
SURFACE = json.loads(runtime.SURFACE.read_text(encoding="utf-8"))
OPERATIONS = {
    op["operationId"]: (path, method, op)
    for path, item in OPENAPI["paths"].items()
    for method, op in item.items()
    if isinstance(op, dict) and "operationId" in op
}
# Every code the job services raise (EPIC-014..016; item_not_found since EPIC-018).
JOB_ERRORS = {
    "invalid_input",
    "job_not_found",
    "item_not_found",
    "plan_not_found",
    "transition_not_allowed",
    "duplicate",
    "stale_revision",
    "plan_authority_unavailable",
    "authority_unavailable",
    "signing_unavailable",  # EPIC-104: no key to sign a scheduler bundle (ADR-061)
}

LOTS = {name for name, grant in ACCESS["operations"].items() if grant.startswith("lot")}


def test_epic_017_contrato_versions_and_operations():
    assert OPENAPI["info"]["version"] == SURFACE["http"]["version"] == "2.35.0"
    assert CATALOG["baseline_version"] == "2.35.0"
    # 2.9.0: get_admin_governor; 2.10.0: pause and resume one image (EPIC-067);
    # 2.11.0: the job priority; 2.12.0: project quotas (EPIC-068);
    # 2.13.0: extensible wait reasons; 2.14.0: timeline and metrics;
    # 2.15.0: progress and ETA; 2.16.0: SLOs; 2.17.0: diagnosis (EPIC-069);
    # 2.18.0: the checkpoint decision of each attempt; 2.19.0: released (EPIC-066).
    # 2.20.0: the scheduler bundle of a job (EPIC-104).
    # 2.21.0: own account, accounts and the server screen (EPIC-031).
    # 2.35.0: the queue of lots (EPIC-113).
    assert len(CATALOG["operations"]) == len(OPERATIONS) == 118
    catalog = {op["operation_id"]: op for op in CATALOG["operations"]}
    with (ROOT / "contracts/http/API_CONTRACT_INDEX.csv").open(encoding="utf-8") as index:
        rows = {row["operation_id"]: row for row in csv.DictReader(index)}
    for operation, permission in ACCESS["operations"].items():
        _path, _method, op = OPERATIONS[operation]
        assert op["x-required-permission"] == catalog[operation]["permission"] == permission
        assert rows[operation]["permission"] == permission
        assert (ROOT / catalog[operation]["contract_file"]).is_file()


def test_epic_017_contrato_resume_is_an_idempotent_command():
    path, method, op = OPERATIONS["post_jobs_jobid_resume"]
    assert (path, method) == ("/jobs/{jobId}/resume", "post")
    assert op["x-idempotency"] == "required" and "requestBody" not in op
    parameters = [p.get("$ref") or p["name"] for p in op["parameters"]]
    assert parameters == ["jobId", "#/components/parameters/IdempotencyKey"]
    ok = op["responses"]["202"]["content"]["application/json"]["schema"]["$ref"]
    assert ok == "#/components/schemas/PostJobsJobidResumeResponse"
    schema = OPENAPI["components"]["schemas"]["PostJobsJobidResumeResponse"]
    assert schema["properties"]["data"]["$ref"] == "#/components/schemas/AcceptedOperation"
    assert set(SURFACE["idempotency"]["operations"]) == {
        name
        for name, (_p, _m, o) in OPERATIONS.items()
        if name in ACCESS["operations"] and o["x-idempotency"] == "required"
    }


def test_epic_017_contrato_events_offer_polling_and_sse_on_one_cursor():
    _path, _method, op = OPERATIONS["get_jobs_jobid_events"]
    content = op["responses"]["200"]["content"]
    assert set(content) == {"application/json", "text/event-stream"}
    names = [p["name"] for p in op["parameters"]]
    assert names == ["jobId", "afterSequence", "limit", "Last-Event-ID"]
    limit = next(p for p in op["parameters"] if p["name"] == "limit")["schema"]
    page = OPENAPI["components"]["schemas"]["PageMeta"]["properties"]["limit"]
    assert limit["maximum"] == 500 and page["maximum"] == 200  # clamped, never breaking
    sse = SURFACE["sse"]
    assert sse["media_type"] == "text/event-stream" and sse["operation"] == op["operationId"]
    assert (sse["poll_interval_seconds"], sse["heartbeat_seconds"]) == (1, 15)
    assert sse["max_duration_seconds"] == 300
    assert "never the broker" in sse["source"]


def test_epic_017_contrato_every_job_error_has_a_problem_code():
    mapping = SURFACE["errors"]["map"]
    assert set(mapping) == JOB_ERRORS
    for operation in ACCESS["operations"].keys() - LOTS:  # the lots have their own refusals
        allowed = set(OPERATIONS[operation][2]["x-error-codes"])
        assert set(mapping.values()) <= allowed
        assert SURFACE["errors"]["unknown"] in allowed


def test_epic_113_contrato_every_lot_refusal_has_a_problem_code():
    create = set(OPERATIONS["post_projects_projectid_lots"][2]["x-error-codes"])
    assert set(LotError.PUBLIC.values()) <= create
    for operation in LOTS:
        codes = set(OPERATIONS[operation][2]["x-error-codes"])
        assert codes <= set(LOT_ERRORS) and {"unauthorized", "forbidden"} <= codes
    assert len(LOTS) == 32


def test_epic_017_contrato_grants_follow_the_owner_decision():
    roles = {role: set(items) for role, items in ACCESS["project_role_grants"].items()}
    # EPIC-019: the governor is the machine's; administrators read it, no project role does.
    # EPIC-068: only administrators set a job's priority and a project's quota.
    instance = set(ACCESS["instance_grants"]["administrator"])
    assert instance == {"admin_governor:read", "job_priority:update", "project_quota:update",
                        "lot_queue:cancel", "lot_history:read_all"}  # fmt: skip
    # EPIC-113: every account sees the queue of lots; an administrator cancels any lot.
    # EPIC-034: and the history of the finished ones; an administrator, of every project.
    everyone = ["lot_queue:read", "lot_history:read"]
    assert ACCESS["instance_grants"]["any_account"] == everyone
    assert ACCESS["instance_grants"]["project_scope"] is False
    assert not instance & set().union(*roles.values())
    everything = set(ACCESS["operations"].values()) - instance - set(everyone)
    assert instance <= PUBLIC_ACTIONS
    assert roles == {
        "owner": everything,
        "editor": everything,
        # EPIC-018: whoever follows a job also lists its images.
        "reviewer": {"job:read", "job_event:list", "job_item:list", "lot:read"},
        "viewer": {"job:read", "job_event:list", "job_item:list", "lot:read"},
    }
    assert everything <= PUBLIC_ACTIONS
    assert ACCESS["administrator_project_bypass"] is False


@pytest.mark.parametrize(
    "change",
    (
        lambda access, surface: access.update(version="2.0.0"),
        lambda access, surface: surface.update(version="2.0.0"),
        lambda access, surface: access.update(administrator_project_bypass=True),
        lambda access, surface: access.pop("project_role_grants"),
    ),
)
def test_untrusted_contract_fails_closed(tmp_path, change):
    access, surface = copy.deepcopy(ACCESS), copy.deepcopy(SURFACE)
    change(access, surface)
    (tmp_path / "access.json").write_text(json.dumps(access), encoding="utf-8")
    (tmp_path / "rest-sse.json").write_text(json.dumps(surface), encoding="utf-8")

    class Tx:
        access = None

    with pytest.raises(Denied):
        runtime.build_job_surface(
            Tx(),
            "dbname=x",
            access_path=tmp_path / "access.json",
            contract_path=tmp_path / "rest-sse.json",
        )
