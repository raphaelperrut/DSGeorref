"""EPIC-018 Lote 3: REST of the batch (OpenAPI 2.8.0): images, pause and per-image cancel.

Through the development app: BC-002 decides per project role, commands are idempotent
and every error is Problem Details (REQ-RUN-006/007).
"""

import uuid
from urllib.parse import urlencode

import pytest
import yaml
from conftest import ROOT, key
from dsgeorref.contexts.job_orchestration.adapters.http import runtime
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine
from dsgeorref.contexts.job_orchestration.domain.jobs.model import Plan, UnitSpec
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
NEW = {
    "post_jobs_jobid_pause": ("/jobs/{jobId}/pause", "post", "job:pause"),
    "get_jobs_jobid_items": ("/jobs/{jobId}/items", "get", "job_item:list"),
    "post_jobs_jobid_items_itemid_cancel": (
        "/jobs/{jobId}/items/{itemId}/cancel",
        "post",
        "job_item:cancel",
    ),
}


def validate(name, document):
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


def problem(response, status, code):
    assert response.status_code == status, response.body
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


def batch(api, project, images, stages=2):
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(f"test.s{s}", f"plan://{plan_id}/{image}/{s}", "standard", item=image)
        for image in images
        for s in range(stages)
    )
    api.plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    return plan_id


def started(api, who, project, images, stages=2):
    response = api.create(who, project, plan=batch(api, project, images, stages))
    assert response.status_code == 201, response.body
    return response.json()["data"]["jobId"]


def listing(api, who, job, **query):
    path = f"/api/v1/jobs/{job}/items" + (f"?{urlencode(query)}" if query else "")
    return api.http.get(path, headers=api.headers(who))


def item_id(api, job, name):
    return str(
        api.env.sql("SELECT id FROM jobs.items WHERE job_id = %s AND key = %s", (job, name))[0][0]
    )


# Contract -----------------------------------------------------------------------------------


def test_epic_018_contrato_operations_permissions_and_schemas():
    access = runtime.ACCESS.read_text(encoding="utf-8")
    for operation, (path, method, permission) in NEW.items():
        op = OPENAPI["paths"][path][method]
        assert op["operationId"] == operation and op["x-required-permission"] == permission
        assert f'"{operation}": "{permission}"' in access
    items = OPENAPI["paths"]["/jobs/{jobId}/items"]["get"]
    assert [p.get("name") for p in items["parameters"]] == ["jobId", "cursor", "limit"]
    assert items["x-idempotency"] == "not-applicable"
    for command in ("post_jobs_jobid_pause", "post_jobs_jobid_items_itemid_cancel"):
        path, method, _ = NEW[command]
        op = OPENAPI["paths"][path][method]
        assert op["x-idempotency"] == "required" and "requestBody" not in op
    job = OPENAPI["components"]["schemas"]["Job"]
    assert "paused" in job["properties"] and "paused" not in job["required"]
    item = OPENAPI["components"]["schemas"]["JobItem"]
    assert item["properties"]["state"]["enum"] == [
        "pending",
        "running",
        "succeeded",
        "failed",
        "cancelled",
    ]


# Images -------------------------------------------------------------------------------------


def test_epic_018_dominio_images_page_in_plan_order(api):
    project = api.project(editor="editor", leitor="viewer")
    job = started(api, "editor", project, [f"img-{n:02}" for n in range(10)])
    first = listing(api, "leitor", job, limit=4)  # viewers follow the batch too
    assert first.status_code == 200, first.body
    validate("GetJobsJobidItemsResponse", first.json())
    page = first.json()
    assert [i["key"] for i in page["items"]] == ["img-00", "img-01", "img-02", "img-03"]
    assert page["page"] == {"limit": 4, "nextCursor": "4"}
    keys, cursor = [], None
    while True:
        query = {"limit": 4} | ({"cursor": cursor} if cursor else {})
        body = listing(api, "editor", job, **query).json()
        keys += [i["key"] for i in body["items"]]
        cursor = body["page"]["nextCursor"]
        if cursor is None:
            break
    assert keys == [f"img-{n:02}" for n in range(10)]
    admitted = [i["admitted"] for i in listing(api, "editor", job).json()["items"]]
    assert admitted == [True] * 8 + [False] * 2  # the window of the batch profile
    assert all(i["stages"] == 2 and i["stagesSucceeded"] == 0 for i in page["items"])


def test_epic_018_dominio_each_image_shows_its_verdict(api):
    project = api.project(editor="editor")
    job = started(api, "editor", project, ["a", "b"])
    engine = build_engine(api.env.dsn, "worker-http")
    while (lease := engine.acquire()) is not None:
        spot = api.env.sql(
            "SELECT i.key, u.stage FROM jobs.work_units u JOIN jobs.items i ON i.id = u.item_id "
            "WHERE u.id = %s",
            (lease.unit_id,),
        )[0]
        if spot == ("b", 1):
            engine.fail(lease, "permanent", "b_bad")
        else:
            engine.succeed(lease, f"artifacts://{spot[0]}/{spot[1]}")
    body = listing(api, "editor", job).json()
    validate("GetJobsJobidItemsResponse", body)
    verdicts = {
        i["key"]: (i["state"], i["failureCode"], i["resultRef"], i["stagesSucceeded"])
        for i in body["items"]
    }
    assert verdicts == {
        "a": ("succeeded", None, "artifacts://a/1", 2),
        "b": ("failed", "b_bad", None, 1),
    }
    read = api.http.get(f"/api/v1/jobs/{job}", headers=api.headers("editor")).json()["data"]
    assert read["state"] == "partial"


@pytest.mark.parametrize(
    ("query", "status"),
    (({"cursor": "x"}, 422), ({"cursor": "-1"}, 422), ({"limit": 0}, 422), ({"limit": 201}, 422)),
)
def test_epic_018_dominio_invalid_image_pages(api, query, status):
    project = api.project(editor="editor")
    job = started(api, "editor", project, ["a"])
    problem(listing(api, "editor", job, **query), status, "validation_failed")


def test_epic_018_dominio_images_of_an_unknown_job(api):
    problem(listing(api, "admin", uuid.uuid4()), 404, "not_found")


# Pause --------------------------------------------------------------------------------------


def test_epic_018_dominio_pause_and_resume(api):
    project = api.project(editor="editor", leitor="viewer")
    job = started(api, "editor", project, ["a", "b"])
    path = f"/api/v1/jobs/{job}"
    problem(api.http.post(path + "/pause", headers=api.headers("leitor", key())), 403, "forbidden")
    idempotency = key()
    paused = api.http.post(path + "/pause", headers=api.headers("editor", idempotency))
    assert paused.status_code == 202, paused.body
    validate("PostJobsJobidPauseResponse", paused.json())
    assert paused.json()["data"]["operationId"] == job
    assert paused.json()["data"]["state"] == "accepted"
    again = api.http.post(path + "/pause", headers=api.headers("editor", idempotency))
    assert again.status_code == 202 and again.json() == paused.json()  # replay
    read = api.http.get(path, headers=api.headers("editor")).json()["data"]
    assert (read["state"], read["paused"]) == ("queued", True)
    validate("GetJobsJobidResponse", {"data": read})
    problem(api.http.post(path + "/pause", headers=api.headers("editor", key())), 409, "conflict")
    resumed = api.http.post(path + "/resume", headers=api.headers("editor", key()))
    assert resumed.status_code == 202, resumed.body
    assert api.http.get(path, headers=api.headers("editor")).json()["data"]["paused"] is False
    types = [
        e["type"]
        for e in api.http.get(path + "/events", headers=api.headers("editor")).json()["items"]
    ]
    assert "JobPaused" in types and "JobUnpaused" in types


# Per-image cancellation ---------------------------------------------------------------------


def test_epic_018_dominio_cancel_one_image(api):
    project = api.project(editor="editor", leitor="viewer")
    job = started(api, "editor", project, [f"i{n}" for n in range(9)])
    path = f"/api/v1/jobs/{job}/items"
    waiting = item_id(api, job, "i8")  # outside the window of 8
    problem(
        api.http.post(f"{path}/{waiting}/cancel", headers=api.headers("leitor", key())),
        403,
        "forbidden",
    )
    done = api.http.post(f"{path}/{waiting}/cancel", headers=api.headers("editor", key()))
    assert done.status_code == 202, done.body
    validate("PostJobsJobidItemsItemidCancelResponse", done.json())
    assert done.json()["data"] == {
        "operationId": waiting,
        "state": "cancelled",  # nothing of it was running: it ended at once
        "submittedAt": done.json()["data"]["submittedAt"],
    }
    engine = build_engine(api.env.dsn, "worker-http")
    lease = engine.acquire()
    running = str(
        api.env.sql("SELECT item_id FROM jobs.work_units WHERE id = %s", (lease.unit_id,))[0][0]
    )
    accepted = api.http.post(f"{path}/{running}/cancel", headers=api.headers("editor", key()))
    assert accepted.json()["data"]["state"] == "accepted"  # it stops at its safe point
    assert engine.heartbeat(lease) is True
    states = {i["key"]: i["state"] for i in listing(api, "editor", job).json()["items"]}
    assert states["i8"] == "cancelled"
    job_row = api.http.get(f"/api/v1/jobs/{job}", headers=api.headers("editor")).json()["data"]
    assert job_row["state"] == "running"  # the rest of the batch goes on


@pytest.mark.parametrize("which", ["unknown", "other_job", "ended"])
def test_epic_018_dominio_cancel_image_refusals(api, which):
    project = api.project(editor="editor")
    job = started(api, "editor", project, ["a", "b"], stages=1)
    other = started(api, "editor", project, ["x"], stages=1)
    if which == "unknown":
        target, status, code = str(uuid.uuid4()), 404, "not_found"
    elif which == "other_job":
        target, status, code = item_id(api, other, "x"), 404, "not_found"
    else:
        target = item_id(api, job, "a")
        api.http.post(
            f"/api/v1/jobs/{job}/items/{target}/cancel", headers=api.headers("editor", key())
        )
        status, code = 409, "conflict"
    response = api.http.post(
        f"/api/v1/jobs/{job}/items/{target}/cancel", headers=api.headers("editor", key())
    )
    problem(response, status, code)


def test_epic_018_dominio_commands_need_a_key(api):
    project = api.project(editor="editor")
    job = started(api, "editor", project, ["a"])
    target = item_id(api, job, "a")
    for path in (f"/api/v1/jobs/{job}/pause", f"/api/v1/jobs/{job}/items/{target}/cancel"):
        problem(api.http.post(path, headers=api.headers("editor")), 422, "validation_failed")
