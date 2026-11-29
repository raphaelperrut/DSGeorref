"""EPIC-067 Lote 3: REST of pausing and resuming one image (OpenAPI 2.10.0, REQ-BEX-007).

Through the development app: whoever may pause or resume the job may do it for one of
its images (job:pause, job:resume); commands are idempotent and errors are Problem Details.
"""

import uuid

import yaml
from conftest import ROOT, key
from dsgeorref.contexts.job_orchestration.adapters.http import runtime
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine
from dsgeorref.contexts.job_orchestration.domain.jobs.model import Plan, UnitSpec
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
NEW = {
    "post_jobs_jobid_items_itemid_pause": ("/jobs/{jobId}/items/{itemId}/pause", "job:pause"),
    "post_jobs_jobid_items_itemid_resume": ("/jobs/{jobId}/items/{itemId}/resume", "job:resume"),
}


def validate(name, document):
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


def problem(response, status, code):
    assert response.status_code == status, response.body
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


def started(api, who, project, images, stages=2):
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(f"test.s{s}", f"plan://{plan_id}/{image}/{s}", "standard", item=image)
        for image in images
        for s in range(stages)
    )
    api.plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    response = api.create(who, project, plan=plan_id)
    assert response.status_code == 201, response.body
    return response.json()["data"]["jobId"]


def item_id(api, job, name):
    return str(
        api.env.sql("SELECT id FROM jobs.items WHERE job_id = %s AND key = %s", (job, name))[0][0]
    )


def images(api, who, job):
    response = api.http.get(f"/api/v1/jobs/{job}/items", headers=api.headers(who))
    assert response.status_code == 200, response.body
    return {item["key"]: item for item in response.json()["items"]}


def test_epic_067_contrato_operations_permissions_and_schemas():
    access = runtime.ACCESS.read_text(encoding="utf-8")
    for operation, (path, permission) in NEW.items():
        op = OPENAPI["paths"][path]["post"]
        assert op["operationId"] == operation and op["x-required-permission"] == permission
        assert op["x-idempotency"] == "required" and "requestBody" not in op
        assert f'"{operation}": "{permission}"' in access
    item = OPENAPI["components"]["schemas"]["JobItem"]
    assert item["properties"]["paused"] == {
        "description": item["properties"]["paused"]["description"],
        "type": "boolean",
    }
    assert "paused" in item["required"]


def test_epic_067_dominio_pause_and_resume_one_image(api):
    project = api.project(editor="editor", leitor="viewer")
    job = started(api, "editor", project, ["a", "b"])
    a = item_id(api, job, "a")
    path = f"/api/v1/jobs/{job}/items/{a}"
    problem(api.http.post(f"{path}/pause", headers=api.headers("leitor", key())), 403, "forbidden")
    paused = api.http.post(f"{path}/pause", headers=api.headers("editor", key()))
    assert paused.status_code == 202, paused.body
    validate("PostJobsJobidItemsItemidPauseResponse", paused.json())
    assert paused.json()["data"]["operationId"] == a
    assert paused.json()["data"]["state"] == "accepted"
    listed = images(api, "leitor", job)
    assert listed["a"]["paused"] is True and listed["b"]["paused"] is False
    # The rest of the batch goes on; the paused image starts nothing.
    engine = build_engine(api.env.dsn, "worker-http")
    ran = []
    while (lease := engine.acquire()) is not None:
        ran.append(
            api.env.sql(
                "SELECT i.key FROM jobs.work_units u JOIN jobs.items i ON i.id = u.item_id "
                "WHERE u.id = %s",
                (lease.unit_id,),
            )[0][0]
        )
        engine.succeed(lease, "artifacts://out")
    assert ran == ["b", "b"]
    problem(api.http.post(f"{path}/pause", headers=api.headers("editor", key())), 409, "conflict")
    resumed = api.http.post(f"{path}/resume", headers=api.headers("editor", key()))
    assert resumed.status_code == 202, resumed.body
    validate("PostJobsJobidItemsItemidResumeResponse", resumed.json())
    assert images(api, "editor", job)["a"]["paused"] is False
    assert engine.acquire() is not None  # its first stage runs now


def test_epic_067_dominio_refusals(api):
    project = api.project(editor="editor")
    job = started(api, "editor", project, ["a"])
    other = started(api, "editor", project, ["z"])
    a = item_id(api, job, "a")
    base = f"/api/v1/jobs/{job}/items"
    problem(
        api.http.post(f"{base}/{a}/resume", headers=api.headers("editor", key())), 409, "conflict"
    )
    for target in (str(uuid.uuid4()), item_id(api, other, "z")):
        problem(
            api.http.post(f"{base}/{target}/pause", headers=api.headers("editor", key())),
            404,
            "not_found",
        )
    problem(
        api.http.post(f"{base}/{a}/pause", headers=api.headers("editor")),
        422,
        "validation_failed",
    )
    problem(
        api.http.post(f"{base}/not-a-uuid/pause", headers=api.headers("editor", key())),
        422,
        "validation_failed",
    )


def test_epic_067_dominio_pause_replays_with_the_same_key(api):
    project = api.project(editor="editor")
    job = started(api, "editor", project, ["a"])
    a, same = item_id(api, job, "a"), key()
    path = f"/api/v1/jobs/{job}/items/{a}/pause"
    first = api.http.post(path, headers=api.headers("editor", same))
    again = api.http.post(path, headers=api.headers("editor", same))
    assert first.status_code == again.status_code == 202
    assert first.json() == again.json()
