"""EPIC-020 (#179): a personal access token may carry project actions (REQ-AUTH-*, ADR-010).

Owner decision of 2026-11-29: the scope limits the token, the role decides. A token
without a project may hold job, asset and project scopes; each call needs both the scope
and the caller's current role on the project of the resource, so the token never can
more than its user. Through the development app and real BC-002 decisions.
"""

import json

import pytest
from conftest import ROOT, key
from dsgeorref.contexts.identity_access.domain.local_identity.policy import (
    PROJECT_ACTIONS,
    PUBLIC_ACTIONS,
)


def token(api, who, scopes):
    response = api.http.post(
        "/api/v1/auth/tokens",
        json={"name": "cli", "scopes": scopes},
        headers=api.headers(who, key()),
    )
    assert response.status_code == 201, response.body
    return {"Authorization": f"Bearer {response.json()['data']['token']}"}


def job(api, project):
    response = api.create("admin", project)
    assert response.status_code == 201, response.body
    return response.json()["data"]["jobId"]


def cancel(api, bearer, job_id):
    return api.http.post(
        f"/api/v1/jobs/{job_id}/cancel", json={}, headers=bearer | {"Idempotency-Key": key()}
    )


def test_project_actions_are_the_published_project_role_grants():
    sources = [
        "contracts/contexts/identity_access/plt/usuarios-e-papeis-da-instancia/policy.json",
        "contracts/contexts/project_workspace/dat/"
        "raizes-de-workspace-api-de-navegacao-segura-catalogo-h/access.json",
        "contracts/contexts/job_orchestration/job/"
        "rest-sse-e-polling-de-reconciliacao-com-contratos-vers/access.json",
        "contracts/contexts/processing_plan/geo/api-de-planos/access.json",
    ]
    published = set()
    for source in sources:
        document = json.loads((ROOT / source).read_text(encoding="utf-8"))
        grants = document.get("project_role_grants") or document["authorization"]["role_grants"]
        published |= set().union(*map(set, grants.values()))
    assert published == PROJECT_ACTIONS
    assert PROJECT_ACTIONS <= PUBLIC_ACTIONS


def test_a_viewer_token_reads_jobs_of_its_projects_and_cannot_cancel(api):
    project = api.project(leitor="viewer")
    job_id = job(api, project)
    bearer = token(api, "leitor", ["job:read", "job:cancel"])  # the scope alone is not enough
    assert api.http.get(f"/api/v1/jobs/{job_id}", headers=bearer).status_code == 200
    assert cancel(api, bearer, job_id).status_code == 403  # the viewer role decides


def test_a_token_never_reaches_a_project_where_its_user_has_no_role(api):
    project = api.project()  # leitor is not a member
    job_id = job(api, project)
    bearer = token(api, "leitor", ["job:read"])
    assert api.http.get(f"/api/v1/jobs/{job_id}", headers=bearer).status_code == 403


def test_the_scope_limits_even_the_owner(api):
    project = api.project(editor="owner")
    job_id = job(api, project)
    reader = token(api, "editor", ["job:read"])
    assert cancel(api, reader, job_id).status_code == 403  # no job:cancel scope
    canceller = token(api, "editor", ["job:read", "job:cancel"])
    assert cancel(api, canceller, job_id).status_code == 202


@pytest.mark.parametrize(
    ("scopes", "path"),
    (
        (["project:list"], "/api/v1/jobs/{job}"),
        (["job:read"], "/api/v1/projects/{project}"),
        (["project:read"], "/api/v1/jobs/{job}/items"),
    ),
)
def test_a_token_without_the_scope_reaches_nothing(api, scopes, path):
    project = api.project(editor="owner")
    job_id = job(api, project)
    bearer = token(api, "editor", scopes)
    assert api.http.get(path.format(job=job_id, project=project), headers=bearer).status_code == 403


def test_project_scopes_still_read_projects_and_assets_of_the_caller(api):
    project = api.project(leitor="viewer")
    bearer = token(api, "leitor", ["project:read"])
    response = api.http.get(f"/api/v1/projects/{project}", headers=bearer)
    assert response.status_code == 200, response.body


def test_unknown_scopes_are_still_refused(api):
    response = api.http.post(
        "/api/v1/auth/tokens",
        json={"name": "cli", "scopes": ["job:destroy"]},
        headers=api.headers("editor", key()),
    )
    assert response.status_code in (403, 422)


def test_scopes_of_another_context_do_not_spoil_a_token(api):
    # The catalog (BC-003) does not grant the BC-010 instance action: it must not refuse
    # the whole token for it (scopes are checked at issue, then per call).
    bearer = token(api, "admin", ["project:list", "admin_governor:read"])
    assert api.http.get("/api/v1/projects", headers=bearer).status_code == 200
    assert api.http.get("/api/v1/admin/governor", headers=bearer).status_code == 200


def test_a_lost_privilege_is_refused_at_the_next_call(api):
    import psycopg

    project = api.project(editor="owner")
    job_id = job(api, project)
    bearer = token(api, "editor", ["job:read", "job:cancel"])
    assert api.http.get(f"/api/v1/jobs/{job_id}", headers=bearer).status_code == 200
    with psycopg.connect(api.env.dsn) as connection:  # demoted: the token keeps its scopes
        connection.execute(
            "UPDATE identity.memberships SET role = 'viewer' WHERE project_id = %s", (project,)
        )
    assert cancel(api, bearer, job_id).status_code == 403
    admin = token(api, "admin", ["admin_governor:read"])
    with psycopg.connect(api.env.dsn) as connection:
        connection.execute("UPDATE identity.accounts SET administrator = false")
    assert api.http.get("/api/v1/admin/governor", headers=admin).status_code == 403


def test_req_auth_impl_006_a_lost_instance_scope_invalidates_the_token_in_bc_010(api):
    import psycopg

    project = api.project()  # the administrator owns it
    job_id = job(api, project)
    bearer = token(api, "admin", ["job:read", "admin_governor:read"])
    assert api.http.get(f"/api/v1/jobs/{job_id}", headers=bearer).status_code == 200
    with psycopg.connect(api.env.dsn) as connection:
        connection.execute("UPDATE identity.accounts SET administrator = false")
    # Still the owner of the project, but the token carries a scope its user lost.
    assert api.http.get(f"/api/v1/jobs/{job_id}", headers=bearer).status_code == 403


@pytest.mark.parametrize(
    "path", ("/api/v1/jobs/{job}", "/api/v1/jobs/{job}/items", "/api/v1/jobs/{job}/events")
)
def test_an_unauthenticated_caller_learns_nothing_about_job_ids(api, path):
    """#179: authenticate first. A forged token gets 401 whether the job exists or not;
    only an authenticated caller can tell not_found (404) from forbidden (403)."""
    project = api.project()
    real = job(api, project)
    unknown = "00000000-0000-7000-8000-000000000000"
    forged = {"Authorization": "Bearer pat_" + "forged" * 4}
    for target in (real, unknown):
        assert api.http.get(path.format(job=target), headers=forged).status_code == 401
    outsider = token(api, "estranho", ["job:read", "job_item:list", "job_event:list"])
    assert api.http.get(path.format(job=real), headers=outsider).status_code == 403
    assert api.http.get(path.format(job=unknown), headers=outsider).status_code == 404


def test_commands_on_jobs_also_authenticate_first(api):
    forged = {"Authorization": "Bearer pat_" + "forged" * 4, "Idempotency-Key": key()}
    unknown = "00000000-0000-7000-8000-000000000000"
    response = api.http.post(f"/api/v1/jobs/{unknown}/cancel", json={}, headers=forged)
    assert response.status_code == 401
