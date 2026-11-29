"""EPIC-068 Lote 2: REST of the job priority (OpenAPI 2.11.0, REQ-BEX-004).

Only an administrator sets it (job_priority:update, an instance action): anyone else is
refused before the job is read. The job shows its priority; the governor shows the queue.
"""

import uuid

import pytest
import yaml
from conftest import ROOT, key
from dsgeorref.contexts.job_orchestration.adapters.http import runtime
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))


def validate(name, document):
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


def problem(response, status, code):
    assert response.status_code == status, response.body
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


def job(api, who="admin", project=None):
    project = project or api.project()
    response = api.create(who, project)
    assert response.status_code == 201, response.body
    return response.json()["data"]["jobId"]


def set_priority(api, who, job_id, priority, idempotency=None):
    return api.http.post(
        f"/api/v1/jobs/{job_id}/priority",
        json={"priority": priority},
        headers=api.headers(who, idempotency or key()),
    )


def test_epic_068_contrato_operation_permission_and_schemas():
    op = OPENAPI["paths"]["/jobs/{jobId}/priority"]["post"]
    assert op["operationId"] == "post_jobs_jobid_priority"
    assert op["x-required-permission"] == "job_priority:update"
    assert op["x-idempotency"] == "required" and op["requestBody"]["required"] is True
    request = OPENAPI["components"]["schemas"]["PostJobsJobidPriorityRequest"]
    assert request["properties"]["priority"]["enum"] == ["low", "normal", "high"]
    assert OPENAPI["components"]["schemas"]["Job"]["properties"]["priority"]["enum"] == [
        "low",
        "normal",
        "high",
    ]
    access = runtime.ACCESS.read_text(encoding="utf-8")
    assert '"post_jobs_jobid_priority": "job_priority:update"' in access


def test_epic_068_dominio_an_administrator_sets_the_priority(api):
    job_id = job(api)
    response = set_priority(api, "admin", job_id, "high")
    assert response.status_code == 202, response.body
    validate("PostJobsJobidPriorityResponse", response.json())
    assert response.json()["data"]["operationId"] == job_id
    shown = api.http.get(f"/api/v1/jobs/{job_id}", headers=api.headers("admin"))
    validate("GetJobsJobidResponse", shown.json())
    assert shown.json()["data"]["priority"] == "high"
    problem(set_priority(api, "admin", job_id, "high"), 409, "conflict")
    problem(set_priority(api, "admin", str(uuid.uuid4()), "low"), 404, "not_found")


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_epic_068_seguranca_only_administrators_set_it(api, role):
    project = api.project(editor=role)
    job_id = job(api, project=project)
    problem(set_priority(api, "editor", job_id, "high"), 403, "forbidden")
    # Refused before the job is read: an unknown id answers the same.
    problem(set_priority(api, "editor", str(uuid.uuid4()), "high"), 403, "forbidden")


@pytest.mark.parametrize(
    "body", [{"priority": "urgent"}, {}, {"priority": "high", "extra": 1}, {"priority": None}]
)
def test_epic_068_dominio_invalid_bodies(api, body):
    job_id = job(api)
    response = api.http.post(
        f"/api/v1/jobs/{job_id}/priority", json=body, headers=api.headers("admin", key())
    )
    problem(response, 422, "validation_failed")


def test_epic_068_dominio_replay_and_key(api):
    job_id = job(api)
    same = key()
    first = set_priority(api, "admin", job_id, "low", same)
    again = set_priority(api, "admin", job_id, "low", same)
    assert first.status_code == again.status_code == 202
    assert first.json() == again.json()
    problem(set_priority(api, "admin", job_id, "high", same), 409, "conflict")
    missing = api.http.post(
        f"/api/v1/jobs/{job_id}/priority", json={"priority": "high"}, headers=api.headers("admin")
    )
    problem(missing, 422, "validation_failed")


def test_epic_068_dominio_the_governor_shows_the_queue(api):
    response = api.http.get("/api/v1/admin/governor", headers=api.headers("admin", browser=False))
    assert response.status_code == 200, response.body
    validate("GetAdminGovernorResponse", response.json())
    assert response.json()["data"]["queue"] == []
