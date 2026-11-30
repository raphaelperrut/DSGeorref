"""EPIC-069 Lote 5 (#233): the role-based diagnosis of a job (REQ-SMO-004, Owner decision 5).

Whoever reads a job reads why it does not progress, its effective priority and its project's
quota, never another project. The safe actions offered are those the caller's role permits
and that apply now; running one goes through its audited command. Both records, the job's
events and BC-002's observations, are append-only.
"""

import uuid

import psycopg
import pytest
import yaml
from conftest import ROOT, key
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))


def validate(name, document):
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def diagnose(api, who, job_id):
    response = api.http.get(f"/api/v1/jobs/{job_id}/diagnosis", headers=api.headers(who))
    if response.status_code == 200:
        validate("GetJobsJobidDiagnosisResponse", response.json())
    return response


def command(api, who, job_id, name, body=None):
    return api.http.post(
        f"/api/v1/jobs/{job_id}/{name}", json=body, headers=api.headers(who, key())
    )


def actions(api, who, job_id):
    response = diagnose(api, who, job_id)
    assert response.status_code == 200, response.body
    return [action["action"] for action in response.json()["data"]["actions"]]


def denied(dsn, action):
    rows = sql(
        dsn,
        "SELECT count(*) FROM identity.observations WHERE action = %s AND outcome = 'DENIED'",
        (action,),
    )
    return rows[0][0]


def test_role_based_scheduler_diagnostics_safe_controls_and_append_only_audit(api):
    dsn = api.env.dsn
    project = api.project(editor="editor", leitor="viewer")
    other = api.project(editor="editor")  # another project: nothing of it may show
    quota = api.http.request(
        "PUT",
        f"/api/v1/admin/projects/{project}/quota",
        headers=api.headers("admin", key()),
        json_body={"maxStages": 1},
    )
    assert quota.status_code == 200, quota.body
    created = api.create("admin", project, units=3)
    assert created.status_code == 201, created.body
    job_id = created.json()["data"]["jobId"]
    rival = api.create("admin", other, units=2).json()["data"]["jobId"]
    engine = build_engine(dsn, "diagnosis")
    leases = [engine.acquire(), engine.acquire()]
    assert {lease.job_id for lease in leases} == {uuid.UUID(job_id), uuid.UUID(rival)}
    # The other project has no quota: its second stage runs; the job's other two wait.
    assert engine.acquire().job_id == uuid.UUID(rival)
    assert engine.acquire() is None

    # One waiting image is paused: it no longer waits for the governor, it waits for its owner.
    items = api.http.get(f"/api/v1/jobs/{job_id}/items", headers=api.headers("admin")).json()
    last = items["items"][-1]["itemId"]
    assert command(api, "editor", job_id, f"items/{last}/pause").status_code == 202
    # What holds the job back, for whoever reads it: its own stages and its project's quota.
    seen = diagnose(api, "leitor", job_id).json()["data"]
    assert (seen["running"], seen["paused"], seen["priority"], seen["agingFactor"]) == (
        1,
        False,
        "normal",
        1.0,
    )
    assert [(w["reason"], w["stages"]) for w in seen["waiting"]] == [("project_quota", 1)]
    assert seen["pausedItems"] == 1
    assert seen["quota"] == {"share": None, "maxStages": 1, "globalShare": 0.6}
    assert rival not in str(seen) and str(other) not in str(seen)
    # Safe actions by role, and only those that apply now. Listing what a role may do is not
    # a request: it leaves no denial behind.
    refusals = sql(dsn, "SELECT count(*) FROM identity.observations WHERE outcome = 'DENIED'")
    assert actions(api, "leitor", job_id) == []
    assert actions(api, "editor", job_id) == ["pause", "cancel"]
    assert actions(api, "admin", job_id) == ["pause", "cancel", "priority", "quota"]
    assert sql(dsn, "SELECT count(*) FROM identity.observations WHERE outcome = 'DENIED'") == (
        refusals
    )
    # Someone outside the project is refused, and that refusal is audited.
    before = denied(dsn, "job:read")
    assert diagnose(api, "estranho", job_id).status_code == 403
    assert denied(dsn, "job:read") == before + 1
    before = denied(dsn, "job:pause")

    # A viewer trying a control is refused and audited; an editor's control runs and is
    # recorded in the job's events.
    assert command(api, "leitor", job_id, "pause").status_code == 403
    assert denied(dsn, "job:pause") == before + 1
    assert command(api, "editor", job_id, "pause").status_code == 202
    paused = diagnose(api, "editor", job_id).json()["data"]
    assert paused["paused"] is True
    assert [a["action"] for a in paused["actions"]] == ["resume", "cancel"]
    high = command(api, "admin", job_id, "priority", {"priority": "high"})
    assert high.status_code == 202, high.body
    seen = diagnose(api, "admin", job_id).json()["data"]
    assert (seen["priority"], seen["agingFactor"]) == ("high", 4.0)
    assert [event["type"] for event in seen["audit"]] == [
        "JobPriorityChanged",
        "JobPaused",
        "ItemPaused",
    ]
    sequences = [event["sequence"] for event in seen["audit"]]
    assert sequences == sorted(sequences, reverse=True)

    # Both records are append-only.
    for statement in (
        "UPDATE jobs.job_events SET type = 'Edited'",
        "DELETE FROM jobs.job_events",
        "UPDATE identity.observations SET outcome = 'ALLOWED'",
        "DELETE FROM identity.observations",
    ):
        with pytest.raises(psycopg.Error):
            sql(dsn, statement)


def test_epic_069_dominio_a_finished_job_offers_only_what_still_applies(api):
    project = api.project(editor="editor")
    job_id = api.create("admin", project, units=1).json()["data"]["jobId"]
    engine = build_engine(api.env.dsn, "diagnosis-done")
    lease = engine.acquire()
    engine.fail(lease, "permanent", "bad_input")
    # A failed job: no pause, cancel or priority; its failed work may be resumed.
    assert actions(api, "editor", job_id) == ["resume"]
    assert actions(api, "admin", job_id) == ["resume", "quota"]
    missing = diagnose(api, "admin", str(uuid.uuid4()))
    assert missing.status_code == 404


def test_epic_069_dominio_resume_is_offered_only_for_failed_work(api):
    project = api.project(editor="editor")
    job_id = api.create("admin", project, units=2).json()["data"]["jobId"]
    items = api.http.get(f"/api/v1/jobs/{job_id}/items", headers=api.headers("admin")).json()
    _first, second = (item["itemId"] for item in items["items"])
    assert command(api, "editor", job_id, f"items/{second}/cancel").status_code == 202
    engine = build_engine(api.env.dsn, "diagnosis-partial")
    lease = engine.acquire()
    engine.succeed(lease, "artifacts://done")
    shown = diagnose(api, "editor", job_id).json()["data"]
    # Partial: one image done, one cancelled. Nothing failed, so there is nothing to resume.
    assert shown["state"] == "partial" and shown["actions"] == []
