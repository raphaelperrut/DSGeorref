"""STORY-0090 (#202): REST of jobs through the development app (OpenAPI 2.7.0).

Authorization by project role (BC-002), persistent idempotency (REQ-RUN-007) and every
job error as Problem Details (REQ-RUN-006).
"""

import uuid

import pytest
import yaml
from conftest import ROOT, Api, key
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))


def validate(name, document):
    """Check a response body against an OpenAPI component (refs resolved in place)."""
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


def problem(response, status, code):
    assert response.status_code == status, response.body
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


def test_epic_017_dominio_create_read_and_replay(api):
    project = api.project(editor="editor")
    idempotency = key()
    plan = api.plans.add(project, 2)
    created = api.create("editor", project, idempotency=idempotency, plan=plan)
    assert created.status_code == 201, created.body
    validate("PostProjectsProjectidJobsResponse", created.json())
    job = created.json()["data"]
    assert (job["projectId"], job["state"], job["progress"]) == (str(project), "queued", 0)
    again = api.create("editor", project, idempotency=idempotency, plan=plan)
    assert again.status_code == 201 and again.json()["data"]["jobId"] == job["jobId"]
    other_plan = api.plans.add(project, 1)
    problem(
        api.create("editor", project, idempotency=idempotency, plan=other_plan), 409, "conflict"
    )
    read = api.http.get(f"/api/v1/jobs/{job['jobId']}", headers=api.headers("editor"))
    assert read.status_code == 200
    validate("GetJobsJobidResponse", read.json())
    assert read.json()["data"] == job
    assert api.env.sql("SELECT count(*) FROM jobs.jobs") == [(1,)]


def test_epic_017_dominio_roles_decide_per_project(api):
    project = api.project(editor="editor", leitor="viewer")
    job = api.create("editor", project).json()["data"]
    path = f"/api/v1/jobs/{job['jobId']}"
    # Viewers follow jobs but never run, cancel or resume them.
    assert api.http.get(path, headers=api.headers("leitor")).status_code == 200
    assert api.http.get(path + "/events", headers=api.headers("leitor")).status_code == 200
    problem(api.create("leitor", project), 403, "forbidden")
    problem(api.http.post(path + "/cancel", headers=api.headers("leitor", key())), 403, "forbidden")
    problem(api.http.post(path + "/resume", headers=api.headers("leitor", key())), 403, "forbidden")
    # No membership, no access; the administrator has no project bypass either.
    other = api.project()
    foreign = api.create("admin", other).json()["data"]["jobId"]
    problem(
        api.http.get(f"/api/v1/jobs/{foreign}", headers=api.headers("editor")), 403, "forbidden"
    )
    problem(api.http.get(path, headers=api.headers("estranho")), 403, "forbidden")
    # The administrator created both projects (and owns them); without that membership
    # there is no project bypass.
    api.env.sql(
        "DELETE FROM identity.memberships WHERE project_id = %s AND account_id = %s",
        (other, api.env.accounts["admin"].id),
    )
    problem(api.http.get(f"/api/v1/jobs/{foreign}", headers=api.headers("admin")), 403, "forbidden")
    problem(api.http.get(path, headers={}), 401, "unauthorized")
    problem(
        api.http.get(f"/api/v1/jobs/{uuid.uuid4()}", headers=api.headers("editor")),
        404,
        "not_found",
    )


def test_epic_017_dominio_cancel_answers_an_accepted_operation(api):
    project = api.project(editor="editor")
    job = api.create("editor", project, units=2).json()["data"]
    path = f"/api/v1/jobs/{job['jobId']}/cancel"
    idempotency = key()
    cancelled = api.http.post(
        path, json={"reason": "operador"}, headers=api.headers("editor", idempotency)
    )
    assert cancelled.status_code == 202, cancelled.body
    validate("PostJobsJobidCancelResponse", cancelled.json())
    data = cancelled.json()["data"]
    # Nothing was running: the request ended the job at once.
    assert (data["operationId"], data["state"]) == (job["jobId"], "cancelled")
    replay = api.http.post(path, headers=api.headers("editor", idempotency))
    assert replay.status_code == 202 and replay.json()["data"] == data
    problem(api.http.post(path, headers=api.headers("editor", key())), 409, "conflict")
    problem(
        api.http.post(path, json={"reason": "x" * 501}, headers=api.headers("editor", key())),
        422,
        "validation_failed",
    )


def test_epic_017_dominio_cancel_of_running_work_is_accepted(api):
    project = api.project(editor="editor")
    job = api.create("editor", project).json()["data"]
    build_engine(api.env.dsn, "worker").acquire()  # the unit is running now
    response = api.http.post(
        f"/api/v1/jobs/{job['jobId']}/cancel", headers=api.headers("editor", key())
    )
    assert response.status_code == 202
    assert response.json()["data"]["state"] == "accepted"
    state = api.http.get(f"/api/v1/jobs/{job['jobId']}", headers=api.headers("editor"))
    assert state.json()["data"]["state"] == "cancelling"


def test_epic_017_dominio_resume_partial_work(api):
    project = api.project(editor="editor")
    job = api.create("editor", project, units=2).json()["data"]
    engine = build_engine(api.env.dsn, "worker")
    engine.succeed(engine.acquire(), "artifacts://done")
    engine.fail(engine.acquire(), "permanent", "bad_input")
    path = f"/api/v1/jobs/{job['jobId']}/resume"
    idempotency = key()
    resumed = api.http.post(path, headers=api.headers("editor", idempotency))
    assert resumed.status_code == 202, resumed.body
    validate("PostJobsJobidResumeResponse", resumed.json())
    assert resumed.json()["data"]["state"] == "accepted"
    assert api.http.post(path, headers=api.headers("editor", idempotency)).status_code == 202
    read = api.http.get(f"/api/v1/jobs/{job['jobId']}", headers=api.headers("editor"))
    assert read.json()["data"]["state"] == "queued"
    engine.succeed(engine.acquire(), "artifacts://again")
    problem(api.http.post(path, headers=api.headers("editor", key())), 409, "conflict")


def test_epic_017_dominio_events_page_by_sequence(api):
    project = api.project(editor="editor")
    job = api.create("editor", project, units=3).json()["data"]
    engine = build_engine(api.env.dsn, "worker")
    for _ in range(3):
        engine.succeed(engine.acquire())
    path = f"/api/v1/jobs/{job['jobId']}/events"
    everything = api.http.get(path + "?limit=500", headers=api.headers("editor"))
    assert everything.status_code == 200
    validate("GetJobsJobidEventsResponse", everything.json())
    items = everything.json()["items"]
    assert [e["sequence"] for e in items] == list(range(1, len(items) + 1))
    assert items[0]["type"] == "JobCreated" and items[-1]["payload"]["to"] == "succeeded"
    assert everything.json()["page"] == {"limit": 200, "nextCursor": None}  # clamped
    after = api.http.get(path + "?afterSequence=2&limit=2", headers=api.headers("editor"))
    assert [e["sequence"] for e in after.json()["items"]] == [3, 4]
    for query in ("limit=0", "limit=501", "afterSequence=-1", "limit=x"):
        problem(
            api.http.get(f"{path}?{query}", headers=api.headers("editor")), 422, "validation_failed"
        )


@pytest.mark.parametrize(
    ("body", "status", "code"),
    (
        ({"executionMode": "worker"}, 422, "validation_failed"),
        ({"planId": "x"}, 422, "validation_failed"),
        ({"planId": str(uuid.uuid4()), "executionMode": "fast"}, 422, "validation_failed"),
        ({"planId": str(uuid.uuid4()), "extra": 1}, 422, "validation_failed"),
        ({"planId": str(uuid.uuid4())}, 404, "not_found"),  # unknown plan
    ),
)
def test_epic_017_dominio_invalid_creation(api, body, status, code):
    project = api.project(editor="editor")
    response = api.http.post(
        f"/api/v1/projects/{project}/jobs", json=body, headers=api.headers("editor", key())
    )
    problem(response, status, code)
    assert api.env.sql("SELECT count(*) FROM jobs.jobs") == [(0,)]


def test_epic_017_dominio_commands_need_key_and_browser_guard(api):
    project = api.project(editor="editor")
    problem(
        api.http.post(
            f"/api/v1/projects/{project}/jobs",
            json={"planId": str(uuid.uuid4())},
            headers=api.headers("editor"),
        ),
        422,
        "validation_failed",
    )
    response = api.create("editor", project)
    job = response.json()["data"]["jobId"]
    # A session cookie without the browser provenance cannot mutate.
    problem(
        api.http.post(
            f"/api/v1/jobs/{job}/cancel", headers=api.headers("editor", key(), browser=False)
        ),
        403,
        "forbidden",
    )


def test_epic_017_dominio_by_default_the_jobs_plan_from_bc004(api):
    """EPIC-029 Lote 4 (#285): without an authority given, the composition plans jobs from
    the BC-004 ProcessingPlans; a plan BC-004 does not hold is not found, and no job starts."""
    from dsgeorref.contexts.processing_plan.adapters.api.migration import migrate

    migrate(api.env.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    default = Api(api.env, None)
    project = api.project(editor="editor")
    response = default.http.post(
        f"/api/v1/projects/{project}/jobs",
        json={"planId": str(uuid.uuid4())},
        headers=default.headers("editor", key()),
    )
    problem(response, 404, "not_found")
    assert api.env.sql("SELECT count(*) FROM jobs.jobs") == [(0,)]
