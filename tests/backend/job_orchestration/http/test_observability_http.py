"""EPIC-069 Lotes 2 e 3: REST of the job timeline, the scheduler metrics (OpenAPI 2.14.0) and
the job progress with its ETA (2.15.0).

Whoever follows a job's events reads its timeline (job_event:list); only an administrator
reads the scheduler metrics (admin_governor:read).
"""

import uuid

import pytest
import yaml
from conftest import ROOT
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))


def validate(name, document):
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


def problem(response, status, code):
    assert response.status_code == status, response.body
    assert response.json()["code"] == code


def ran(api, project, units=2):
    response = api.create("admin", project, units=units)
    assert response.status_code == 201, response.body
    job_id = response.json()["data"]["jobId"]
    engine = build_engine(api.env.dsn, "observe-http")
    for _ in range(units):
        lease = engine.acquire()
        engine.succeed(lease, f"artifacts://{lease.unit_id}")
    return job_id


def timeline(api, who, job_id, query=""):
    return api.http.get(f"/api/v1/jobs/{job_id}/attempts{query}", headers=api.headers(who))


@pytest.mark.parametrize("who", ["admin", "editor", "leitor"])
def test_epic_069_dominio_whoever_follows_a_job_reads_its_timeline(api, who):
    project = api.project(editor="editor", leitor="viewer")
    job_id = ran(api, project)
    response = timeline(api, who, job_id)
    assert response.status_code == 200, response.body
    validate("GetJobsJobidAttemptsResponse", response.json())
    items = response.json()["items"]
    assert [a["state"] for a in items] == ["succeeded", "succeeded"]
    assert all(a["durationSeconds"] >= 0 and a["priority"] == "normal" for a in items)
    first = timeline(api, who, job_id, "?limit=1").json()
    assert len(first["items"]) == 1 and first["page"]["nextCursor"] == "1"
    second = timeline(api, who, job_id, "?limit=1&cursor=1").json()
    assert second["items"][0]["attemptId"] == items[1]["attemptId"]


MANIFEST = {"format": "unit-state/1", "codeVersion": "1.0.0", "inputs": {}, "schemas": {}}


def test_epic_066_the_timeline_shows_each_attempts_checkpoint_decision(api):
    """EPIC-066 Lote 2 (OpenAPI 2.18.0): the latest restore of each attempt, never digests."""
    project = api.project(leitor="viewer")
    response = api.create("admin", project, units=2)
    assert response.status_code == 201, response.body
    job_id = response.json()["data"]["jobId"]
    engine = build_engine(api.env.dsn, "observe-checkpoints")
    judged = engine.acquire()
    assert engine.checkpoint(judged, MANIFEST) is None  # none
    engine.save_checkpoint(judged, MANIFEST, "checkpoints://unit/1", "c" * 64)
    assert engine.checkpoint(judged, {**MANIFEST, "codeVersion": "2.0.0"}) is None
    engine.succeed(judged)
    engine.succeed(engine.acquire())  # never asked for a checkpoint
    response = timeline(api, "leitor", job_id)
    assert response.status_code == 200, response.body
    validate("GetJobsJobidAttemptsResponse", response.json())
    first, second = response.json()["items"]
    decision = first["checkpoint"]
    assert (decision["outcome"], decision["mismatch"]) == ("incompatible", ["codeVersion"])
    assert uuid.UUID(decision["checkpointId"]) and decision["decidedAt"]
    assert second["checkpoint"] is None
    assert b"c" * 64 not in response.body  # neither digest nor manifest leave the server


def test_epic_069_seguranca_the_timeline_follows_the_project(api):
    project = api.project(editor="editor")
    job_id = ran(api, project, units=1)
    problem(timeline(api, "estranho", job_id), 403, "forbidden")
    problem(timeline(api, "admin", str(uuid.uuid4())), 404, "not_found")
    problem(timeline(api, "admin", job_id, "?cursor=-1"), 422, "validation_failed")
    problem(timeline(api, "admin", job_id, "?limit=201"), 422, "validation_failed")


def test_epic_069_dominio_an_administrator_reads_the_metrics(api):
    ran(api, api.project(), units=1)
    response = api.http.get("/api/v1/admin/scheduler/metrics", headers=api.headers("admin"))
    assert response.status_code == 200, response.body
    validate("GetAdminSchedulerMetricsResponse", response.json())
    data = response.json()["data"]
    assert any(r["state"] == "succeeded" and r["kind"] == "other" for r in data["attempts"])


@pytest.mark.parametrize("who", ["editor", "leitor", "estranho"])
def test_epic_069_seguranca_only_administrators_read_the_metrics(api, who):
    api.project(editor="editor", leitor="viewer")
    response = api.http.get("/api/v1/admin/scheduler/metrics", headers=api.headers(who))
    problem(response, 403, "forbidden")


@pytest.mark.parametrize("who", ["admin", "editor", "leitor"])
def test_epic_069_dominio_whoever_reads_a_job_reads_its_progress(api, who):
    project = api.project(editor="editor", leitor="viewer")
    job_id = ran(api, project, units=2)
    response = api.http.get(f"/api/v1/jobs/{job_id}/progress", headers=api.headers(who))
    assert response.status_code == 200, response.body
    validate("GetJobsJobidProgressResponse", response.json())
    data = response.json()["data"]
    assert data["eta"]["state"] == "done" and data["progress"] == 1.0
    assert sum(stage["done"] for stage in data["stages"]) == 2


def test_epic_069_seguranca_progress_follows_the_project(api):
    job_id = ran(api, api.project(editor="editor"), units=1)
    response = api.http.get(f"/api/v1/jobs/{job_id}/progress", headers=api.headers("estranho"))
    problem(response, 403, "forbidden")
    missing = api.http.get(f"/api/v1/jobs/{uuid.uuid4()}/progress", headers=api.headers("admin"))
    problem(missing, 404, "not_found")


def test_epic_069_dominio_an_administrator_reads_the_slos(api):
    response = api.http.get("/api/v1/admin/scheduler/slos", headers=api.headers("admin"))
    assert response.status_code == 200, response.body
    validate("GetAdminSchedulerSlosResponse", response.json())
    assert response.json()["data"]["state"] == "ok"


@pytest.mark.parametrize("who", ["editor", "leitor", "estranho"])
def test_epic_069_seguranca_only_administrators_read_the_slos(api, who):
    api.project(editor="editor", leitor="viewer")
    response = api.http.get("/api/v1/admin/scheduler/slos", headers=api.headers(who))
    problem(response, 403, "forbidden")
