"""EPIC-019 Lote 3: the Resource Governor over REST (OpenAPI 2.9.0, REQ-DIS-002).

GET /admin/governor shows administrators what the machine has, holds and who waits for
what; GET /jobs/{jobId}/items tells why each image waits. Through the development app:
BC-002 decides, every error is Problem Details.
"""

import time
import uuid

import psycopg
import pytest
import yaml
from conftest import ROOT, jobs_fixtures
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import Plan, UnitSpec
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
PATH = "/api/v1/admin/governor"


def validate(name, document):
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


def started(api, project, images, kind="test.ok"):
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(kind, f"plan://{plan_id}/{image}", "standard", item=image) for image in images
    )
    api.plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    response = api.create("admin", project, plan=plan_id)
    assert response.status_code == 201, response.body
    return response.json()["data"]["jobId"]


def governor(api, who="admin"):
    response = api.http.get(PATH, headers=api.headers(who, browser=False))
    assert response.status_code == 200, response.body
    validate("GetAdminGovernorResponse", response.json())
    return response.json()["data"]


def test_epic_019_contrato_operation_permission_and_schema():
    op = OPENAPI["paths"]["/admin/governor"]["get"]
    assert op["operationId"] == "get_admin_governor"
    assert op["x-required-permission"] == "admin_governor:read"
    assert op["x-bounded-context"] == "BC-010"
    item = OPENAPI["components"]["schemas"]["JobItem"]
    assert "waitReason" in item["properties"] and "waitReason" not in item["required"]


def test_epic_019_dominio_an_idle_machine(api):
    data = governor(api)
    assert data["capacity"]["state"] == "fresh"
    assert data["capacity"]["budget"]["cpuMillicores"] == int(64 * 1000 * 0.8)
    assert data["capacity"]["devices"] == []
    assert data["reserved"] == {
        "memoryBytes": 0,
        "cpuMillicores": 0,
        "tempDiskBytes": 0,
        "vramBytes": 0,
    }
    assert (data["running"], data["waiting"], data["openCircuits"]) == (0, [], [])


def test_epic_019_dominio_what_runs_and_what_waits(api):
    jobs_fixtures.seed_capacity(api.env.dsn, cores=2)  # one standard stage at a time
    project = api.project()
    job = started(api, project, ["a", "b", "c"])
    engine = build_engine(api.env.dsn, "http-gov")
    assert engine.acquire() is not None
    assert engine.acquire() is None
    data = governor(api)
    standard = resource_profile().classes["standard"]
    assert data["running"] == 1
    assert data["reserved"]["cpuMillicores"] == standard.cpu_millicores
    assert data["waiting"] == [{"reason": "cpu", "stages": 2}]
    listing = api.http.get(f"/api/v1/jobs/{job}/items", headers=api.headers("admin"))
    assert listing.status_code == 200, listing.body
    validate("GetJobsJobidItemsResponse", listing.json())
    assert [item["waitReason"] for item in listing.json()["items"]] == [None, "cpu", "cpu"]


def test_epic_019_dominio_an_open_circuit_is_listed(api):
    project = api.project()
    started(api, project, ["a", "b", "c"], kind="test.crash")
    engine = build_engine(api.env.dsn, "http-crash", lease_seconds=1)
    assert all(engine.acquire() is not None for _ in range(3))
    time.sleep(1.2)
    engine.recover()
    (circuit,) = governor(api)["openCircuits"]
    assert (circuit["kind"], circuit["failures"]) == ("test.crash", 3)


def test_epic_019_dominio_no_snapshot_is_unknown_capacity(api):
    with psycopg.connect(api.env.dsn) as connection:
        connection.execute("TRUNCATE operations.hardware_snapshots")
    capacity = governor(api)["capacity"]
    assert capacity == {"state": "unknown", "recordedAt": None, "budget": None, "devices": []}


@pytest.mark.parametrize("who", ("editor", "leitor", "estranho"))
def test_epic_019_seguranca_only_administrators_read_the_governor(api, who):
    project = api.project(**{who: "owner"}) if who == "editor" else api.project()
    assert project
    response = api.http.get(PATH, headers=api.headers(who, browser=False))
    assert response.status_code == 403, response.body
    assert response.headers["content-type"].startswith("application/problem+json")


@pytest.mark.parametrize(
    "headers", ({}, {"Cookie": "dsgeorref_session=forged"}, {"Authorization": "Bearer pat_x"})
)
def test_epic_019_seguranca_anonymous_and_forged_callers_are_refused(api, headers):
    assert api.http.get(PATH, headers=headers).status_code == 401
