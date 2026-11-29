"""EPIC-068 Lote 3: REST of project quotas (OpenAPI 2.12.0, REQ-SCH-004).

Only an administrator reads (admin_governor:read) and sets (project_quota:update) a
project's quota; anyone else is refused. Every change shows in the quota's history.
"""

import uuid

import pytest
import yaml
from conftest import ROOT, key
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))


def validate(name, document):
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


def problem(response, status, code):
    assert response.status_code == status, response.body
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


def path(project):
    return f"/api/v1/admin/projects/{project}/quota"


def put(api, who, project, body, idempotency=None):
    headers = api.headers(who, idempotency or key())
    return api.http.request("PUT", path(project), headers=headers, json_body=body)


def test_epic_068_contrato_operations_and_permissions():
    quota = OPENAPI["paths"]["/admin/projects/{projectId}/quota"]
    assert quota["get"]["operationId"] == "get_admin_projects_projectid_quota"
    assert quota["get"]["x-required-permission"] == "admin_governor:read"
    assert quota["put"]["operationId"] == "put_admin_projects_projectid_quota"
    assert quota["put"]["x-required-permission"] == "project_quota:update"
    assert quota["put"]["x-idempotency"] == "required"


def test_epic_068_dominio_an_administrator_sets_and_reads_a_quota(api):
    project = uuid.uuid4()
    empty = api.http.get(path(project), headers=api.headers("admin"))
    assert empty.status_code == 200, empty.body
    validate("GetAdminProjectsProjectidQuotaResponse", empty.json())
    assert empty.json()["data"]["revision"] == 0 and empty.json()["data"]["changes"] == []
    changed = put(api, "admin", project, {"share": 0.3, "maxStages": 2})
    assert changed.status_code == 200, changed.body
    validate("PutAdminProjectsProjectidQuotaResponse", changed.json())
    data = changed.json()["data"]
    assert (data["share"], data["maxStages"], data["revision"]) == (0.3, 2, 1)
    assert data["changes"][0]["shareTo"] == 0.3 and data["changes"][0]["maxStagesFrom"] is None
    cleared = put(api, "admin", project, {})  # absent limits: the global policy again
    assert cleared.json()["data"]["maxStages"] is None and cleared.json()["data"]["revision"] == 2
    problem(put(api, "admin", project, {}), 409, "conflict")


@pytest.mark.parametrize("who", ["editor", "leitor", "estranho"])
def test_epic_068_seguranca_only_administrators(api, who):
    project = api.project(editor="editor", leitor="viewer")
    problem(api.http.get(path(project), headers=api.headers(who)), 403, "forbidden")
    problem(put(api, who, project, {"maxStages": 1}), 403, "forbidden")
    shown = api.http.get(path(project), headers=api.headers("admin"))
    assert shown.json()["data"]["revision"] == 0


@pytest.mark.parametrize(
    "body",
    [
        {"share": 0},
        {"share": 1.5},
        {"share": 0.9},
        {"maxStages": 0},
        {"maxStages": 2000},
        {"maxStages": "2"},
        {"share": "0.3"},
        {"maxStages": 2.5},
        {"other": 1},
    ],
)
def test_epic_068_dominio_invalid_bodies(api, body):
    problem(put(api, "admin", uuid.uuid4(), body), 422, "validation_failed")


def test_epic_068_dominio_replay_and_key(api):
    project, same = uuid.uuid4(), key()
    first = put(api, "admin", project, {"maxStages": 3}, same)
    again = put(api, "admin", project, {"maxStages": 3}, same)
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    problem(put(api, "admin", project, {"maxStages": 4}, same), 409, "conflict")
    missing = api.http.request(
        "PUT", path(project), headers=api.headers("admin"), json_body={"maxStages": 4}
    )
    problem(missing, 422, "validation_failed")
