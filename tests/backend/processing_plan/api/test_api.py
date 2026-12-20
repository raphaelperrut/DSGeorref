"""EPIC-029 Lote 4: API-004 ProcessingPlans and capabilities, persisted in PostgreSQL, and
the jobs planning from them (#285)."""

import json
from pathlib import Path

import jsonschema
import psycopg
import yaml
from conftest import ROOT, key

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
MATCHING = "0ea6661bc606bff7e2c6ca3eb0488d364160b0be7a5559fc7dabc7c7c04c0003"
SEARCH = "68ee5f4795c8345fa64fce7c42b59cfa08a12f624007824626613a35180d38d1"
SGV = "ed7d5c12a634a20977d4e663d2061e32acef5540bf7f5339e59ffea64066554e"
PROFILES = [f"matching_profile:{MATCHING}", f"search_profile:{SEARCH}", f"sgv_profile:{SGV}"]


def _valid(document, schema_name):
    schema = {"$ref": f"#/components/schemas/{schema_name}", "components": OPENAPI["components"]}
    jsonschema.validate(document, schema)


def test_a_plan_is_created_read_previewed_and_runs_as_a_job(api):
    project = api.project(editor="editor", leitor="viewer")
    asset = api.asset(project)
    body = {"assetIds": [asset], "profileIds": PROFILES}
    response = api.plan("editor", project, body, "plano-0000000000001")
    assert response.status_code == 201, response.body
    created = response.json()
    _valid(created, "PostProjectsProjectidProcessingPlansResponse")
    plan = created["data"]
    assert plan["assetIds"] == [asset] and plan["profileIds"] == sorted(PROFILES)
    assert (plan["state"], plan["revision"]) == ("validated", 1)
    # Idempotent: the same key and body replay the plan; another body conflicts.
    again = api.plan("editor", project, body, "plano-0000000000001")
    assert again.status_code == 201 and again.json() == created
    other = api.plan("editor", project, {**body, "profileIds": PROFILES[:2]}, "plano-0000000000001")
    assert other.status_code == 409
    # Every role of the project reads it; nobody outside does.
    read = api.http.get(f"/api/v1/processing-plans/{plan['planId']}", headers=api.headers("leitor"))
    assert read.status_code == 200 and read.json() == created
    _valid(read.json(), "GetProcessingPlansPlanidResponse")
    stranger = api.http.get(
        f"/api/v1/processing-plans/{plan['planId']}", headers=api.headers("estranho")
    )
    assert stranger.status_code == 403
    # Stored immutable, with the content digest of the domain.
    with psycopg.connect(api.env.dsn) as connection:
        row = connection.execute(
            "SELECT digest, document FROM planning.processing_plans WHERE id = %s",
            (plan["planId"],),
        ).fetchone()
    assert row[0] == plan["version"] == row[1]["digest"]
    assert row[1]["capabilities"] == [
        "busca-provavel@1.0.0",
        "classico@1.0.0",
        "sgv@1.0.0",
        "proveniencia@1.0.0",
    ]
    # Preview: the plan's work, per image; the viewer may not preview.
    preview = api.http.post(
        f"/api/v1/processing-plans/{plan['planId']}/preview",
        json={"includeProviderSearch": True},
        headers=api.headers("editor", key()),
    )
    assert preview.status_code == 202, preview.body
    _valid(preview.json(), "PostProcessingPlansPlanidPreviewResponse")
    data = preview.json()["data"]
    assert data["estimatedWorkUnits"] == 2 + 4 + 1 + 1
    assert data["warnings"][0].startswith("provider_search_unavailable")
    denied = api.http.post(
        f"/api/v1/processing-plans/{plan['planId']}/preview",
        json={},
        headers=api.headers("leitor", key()),
    )
    assert denied.status_code == 403
    # The jobs plan from it: one item per image, one unit per stage.
    job = api.create("editor", project, plan=plan["planId"])
    assert job.status_code == 201, job.body
    job_id = job.json()["data"]["jobId"]
    with psycopg.connect(api.env.dsn) as connection:
        kinds = [
            r[0]
            for r in connection.execute(
                "SELECT kind FROM jobs.work_units WHERE job_id = %s ORDER BY created_at, id",
                (job_id,),
            ).fetchall()
        ]
    assert sorted(kinds) == sorted(row[1]["capabilities"])


def test_a_plan_the_planner_cannot_plan_is_a_conflict_with_the_reason(api):
    project = api.project(editor="editor")
    asset = api.asset(project)
    response = api.plan("editor", project, {"assetIds": [asset], "profileIds": PROFILES[:2]})
    assert response.status_code == 409
    problem = response.json()
    assert (
        problem["code"] == "conflict"
        and "verification sem capability elegível" in problem["detail"]
    )
    _valid(problem, "Problem")


def test_the_request_is_validated_before_anything_is_planned(api):
    project = api.project(editor="editor", leitor="viewer")
    asset = api.asset(project)
    cases = [
        ({"assetIds": []}, 422),
        ({"assetIds": ["nao-e-uuid"]}, 422),
        ({"assetIds": [asset], "profileIds": ["matching_profile:abc"]}, 422),
        ({"assetIds": [asset], "profileIds": PROFILES, "providerPolicy": "gratis"}, 422),
        ({"assetIds": [asset], "profileIds": PROFILES, "extra": 1}, 422),
        ({"assetIds": ["0193b1a0-0000-7000-8000-000000000099"], "profileIds": PROFILES}, 404),
    ]
    for body, status in cases:
        response = api.plan("editor", project, body)
        assert response.status_code == status, (body, response.body)
    assert (
        api.plan("leitor", project, {"assetIds": [asset], "profileIds": PROFILES}).status_code
        == 403
    )
    other = api.project(editor="editor")
    foreign = api.plan("editor", other, {"assetIds": [asset], "profileIds": PROFILES})
    assert foreign.status_code == 404  # the asset is not of that project
    missing = api.http.get(
        "/api/v1/processing-plans/0193b1a0-0000-7000-8000-000000000099",
        headers=api.headers("editor"),
    )
    assert missing.status_code == 404


def test_the_provider_policy_pins_the_acquisition_policy(api):
    """EPIC-060 Lote 2 (ADR-069 D6): `providerPolicy` is the SHA-256 of the acquisition
    policy, pinned in the plan as `acquisition_policy` (since 2.3.0); it may not disagree with the
    same pin given in `profileIds`."""
    project = api.project(editor="editor")
    asset = api.asset(project)
    policy = "7" * 64
    response = api.plan("editor", project, {"assetIds": [asset], "profileIds": PROFILES,
                                            "providerPolicy": policy})  # fmt: skip
    assert response.status_code == 201, response.body
    plan = response.json()["data"]
    assert f"acquisition_policy:{policy}" in plan["profileIds"]
    with psycopg.connect(api.env.dsn) as connection:
        row = connection.execute(
            "SELECT document FROM planning.processing_plans WHERE id = %s",
            (plan["planId"],),
        ).fetchone()
    assert row[0]["schema_version"] == "2.4.0"
    assert row[0]["profiles"]["acquisition_policy"] == policy
    both = [*PROFILES, f"acquisition_policy:{'8' * 64}"]
    body = {"assetIds": [asset], "profileIds": both, "providerPolicy": policy}
    assert api.plan("editor", project, body).status_code == 422


def test_capabilities_are_listed_for_administrators(api):
    response = api.http.get("/api/v1/capabilities", headers=api.headers("admin"))
    assert response.status_code == 200, response.body
    _valid(response.json(), "GetCapabilitiesResponse")
    items = {i["capabilityId"]: i for i in response.json()["items"]}
    assert items["busca-provavel@1.0.0"]["available"] is True
    assert items["janela-do-manifesto@1.0.0"] == {
        "capabilityId": "janela-do-manifesto@1.0.0",
        "available": False,
        "reasonCode": "missing_precondition",
        "profileVersions": [],
    }
    assert api.http.get("/api/v1/capabilities", headers=api.headers("editor")).status_code == 403


def test_a_job_of_an_unknown_plan_is_refused(api):
    project = api.project(editor="editor")
    response = api.create("editor", project, plan="0193b1a0-0000-7000-8000-000000000099")
    assert response.status_code == 404, response.body


def test_the_planning_profile_follows_its_schema():
    contract = ROOT / "contracts/contexts/processing_plan/geo/api-de-planos"
    schema = json.loads((contract / "planning-profile.schema.json").read_text(encoding="utf-8"))
    profile = json.loads(
        (ROOT / "infra/processing-plan/planning-profile.json").read_text(encoding="utf-8")
    )
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(profile, schema)
    assert Path(contract / "access.json").is_file()


def test_the_jobs_fail_closed_when_bc004_cannot_answer():
    import pytest
    from dsgeorref.contexts.job_orchestration.adapters.jobs.plans import snapshot_authority
    from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

    def unreachable(_project, _plan):
        raise RuntimeError("planning schema not migrated")

    with pytest.raises(JobError) as error:
        snapshot_authority(unreachable)(None, None)
    assert error.value.code == "plan_authority_unavailable"
    assert snapshot_authority(lambda _p, _q: None)(None, None) is None
