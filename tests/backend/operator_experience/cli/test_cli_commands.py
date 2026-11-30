"""EPIC-020 Lote 1: the read commands on the shared core (REQ-FS1-009), with real tokens.

Each command runs in process on the same composition as the development app. Its
`--json` must be exactly the REST body of the same operation and validate against its
OpenAPI schema; errors leave with the exit code of their Problem code; the token never
shows up in what the CLI prints.
"""

import json
import os
import uuid

import pytest
import yaml
from conftest import ROOT, token
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from dsgeorref.contexts.job_orchestration.adapters.jobs.signing import verify
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
CATALOG = {
    op["operation_id"]: op
    for op in json.loads(
        (ROOT / "contracts/http/OPERATION_CATALOG.json").read_text(encoding="utf-8")
    )["operations"]
}
CLI = json.loads(
    (
        ROOT / "contracts/contexts/operator_experience/cli/"
        "cli-estavel-para-projetos-ingestao-jobs-e-resultados/cli.json"
    ).read_text(encoding="utf-8")
)
ALL = sorted({command["permission"] for command in CLI["commands"].values()})
# What a viewer may hold: the workspace listings are for owners and editors only.
VIEWER = [
    "project:list",
    "project:read",
    "asset:read",
    "job:read",
    "job_item:list",
    "job_event:list",
]


def validate(name, document):
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


@pytest.fixture
def scene(api):
    """A project of the administrator with an ingested asset and a job of two images."""
    env = api.env
    project = api.project(editor="editor", leitor="viewer")
    session = api.headers("admin")
    top = api.http.get(f"/api/v1/workspace/entries?rootId={env.root_id}", headers=session)
    folder = top.json()["items"][0]["entryId"]
    files = api.http.get(
        f"/api/v1/workspace/entries?rootId={env.root_id}&parentId={folder}", headers=session
    ).json()["items"]
    asset = api.http.post(
        f"/api/v1/projects/{project}/assets",
        json={"workspaceEntryId": files[0]["entryId"]},
        headers=api.headers("admin", f"asset-{uuid.uuid4().hex}"),
    )
    assert asset.status_code == 201, asset.body
    job = api.create("admin", project, units=2)
    assert job.status_code == 201, job.body
    return {
        "project": str(project),
        "root": str(env.root_id),
        "folder": folder,
        "asset": asset.json()["data"]["assetId"],
        "job": job.json()["data"]["jobId"],
        "admin": token(api, "admin", ALL),
    }


def calls(scene):
    """(command argv, REST path) for every read command of the contract."""
    return {
        "projects list": (["projects", "list"], "/projects"),
        "projects show": (["projects", "show", scene["project"]], f"/projects/{scene['project']}"),
        "workspace roots": (["workspace", "roots"], "/workspace/roots"),
        "workspace ls": (
            ["workspace", "ls", scene["root"], "--parent", scene["folder"]],
            f"/workspace/entries?rootId={scene['root']}&parentId={scene['folder']}",
        ),
        "assets show": (["assets", "show", scene["asset"]], f"/assets/{scene['asset']}"),
        "jobs show": (["jobs", "show", scene["job"]], f"/jobs/{scene['job']}"),
        "jobs items": (["jobs", "items", scene["job"]], f"/jobs/{scene['job']}/items"),
        "jobs events": (["jobs", "events", scene["job"]], f"/jobs/{scene['job']}/events"),
        "jobs attempts": (["jobs", "attempts", scene["job"]], f"/jobs/{scene['job']}/attempts"),
        "jobs progress": (["jobs", "progress", scene["job"]], f"/jobs/{scene['job']}/progress"),
        "jobs diagnose": (["jobs", "diagnose", scene["job"]], f"/jobs/{scene['job']}/diagnosis"),
        "admin resources": (["admin", "resources"], "/admin/resources"),
        "admin governor": (["admin", "governor"], "/admin/governor"),
        "admin metrics": (["admin", "metrics"], "/admin/scheduler/metrics"),
        "admin slos": (["admin", "slos"], "/admin/scheduler/slos"),
        "admin bundle": (
            ["admin", "bundle", scene["job"]],
            f"/admin/jobs/{scene['job']}/scheduler-bundle",
        ),
        "admin quota": (
            ["admin", "quota", scene["project"]],
            f"/admin/projects/{scene['project']}/quota",
        ),
    }


@pytest.fixture
def signing_key(tmp_path, monkeypatch):
    """A throwaway installation key (ADR-061): the scheduler bundle is never unsigned."""
    key = Ed25519PrivateKey.generate()
    path = tmp_path / "bundle-signing.pem"
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    path.write_bytes(pem)
    monkeypatch.setenv("DSGEOREF_BUNDLE_SIGNING_KEY", str(path))
    return key.public_key()


def same_bundle(body, expected, public):
    """Two bundles of one job differ only in when they were made, the salt of their
    pseudonyms and so their digest and signature: each must verify on its own."""
    first, second = body["data"], expected["data"]
    assert verify(first, public) and verify(second, public)
    for key in ("schema", "job", "profiles", "limits", "redaction"):
        assert first[key] == second[key], key
    outcomes = [(s["kind"], s["outcome"]) for s in first["snapshots"]]
    assert outcomes == [(s["kind"], s["outcome"]) for s in second["snapshots"]]


def test_epic_020_dominio_every_command_answers_the_rest_body(api, cli, scene, signing_key):
    table = calls(scene)
    reads = {n for n, c in CLI["commands"].items() if not c.get("mutation") and n != "jobs wait"}
    assert set(table) == reads
    for name, (argv, path) in table.items():
        result = cli(*argv, "--json", token=scene["admin"])
        assert result.code == 0, (name, result.err)
        body = result.json()
        validate(CATALOG[CLI["commands"][name]["operation"]]["response_schema"], body)
        rest = api.http.get(f"/api/v1{path}", headers=api.headers("admin"))
        assert rest.status_code == 200, (name, rest.body)
        expected = rest.json()
        if name in ("admin governor", "admin metrics", "admin slos"):  # observed when read
            body["data"].pop("observedAt"), expected["data"].pop("observedAt")
        if name == "admin bundle":
            same_bundle(body, expected, signing_key)
            continue
        assert body == expected, name


def test_epic_020_dominio_text_output_for_people(cli, scene):
    items = cli("jobs", "items", scene["job"], "--limit", "1", token=scene["admin"])
    assert items.code == 0, items.err
    lines = items.out.splitlines()
    assert lines[0].split("\t") == ["position", "key", "state", "paused", "waitReason", "resultRef"]
    assert len(lines) == 2
    assert "--cursor 1" in items.err  # where the next page starts
    shown = cli("projects", "show", scene["project"], token=scene["admin"])
    assert f"projectId: {scene['project']}" in shown.out.splitlines()


def test_epic_020_seguranca_the_role_still_decides_for_a_token(api, cli, scene):
    viewer = token(api, "leitor", VIEWER)
    assert cli("jobs", "show", scene["job"], token=viewer).code == 0
    assert cli("admin", "governor", token=viewer).code == 4  # no admin scope, no role
    outsider = token(api, "estranho", VIEWER)
    result = cli("jobs", "show", scene["job"], token=outsider)
    assert result.code == 4 and "proibido" in result.err


@pytest.mark.parametrize(
    ("argv", "code", "problem"),
    (
        (["jobs", "show", str(uuid.UUID(int=7))], 5, "not_found"),
        (["projects", "list", "--cursor", "%%%"], 2, "validation_failed"),
        (["assets", "show", str(uuid.UUID(int=9))], 5, "not_found"),
    ),
)
def test_epic_020_dominio_errors_leave_with_their_code(cli, scene, argv, code, problem):
    result = cli(*argv, "--json", token=scene["admin"])
    assert result.code == code, result.err
    assert result.out == ""
    assert json.loads(result.err)["code"] == problem


def test_epic_020_dominio_usage_errors_are_exit_2(cli, scene):
    assert cli("jobs", "items", scene["job"], "--limit", "0", token=scene["admin"]).code == 2
    assert cli("jobs", "nope", token=scene["admin"]).code == 2


@pytest.mark.parametrize(
    "env",
    (
        {},
        {"DSGEOREF_TOKEN": "pat_forged"},
        {"DSGEOREF_TOKEN": "pat with spaces"},
    ),
)
def test_epic_020_seguranca_no_valid_token_is_unauthorized(cli, scene, env):
    result = cli("projects", "list", **env)
    assert result.code == 3, result.err


def test_epic_020_seguranca_the_token_file_must_be_private(cli, scene, tmp_path):
    path = tmp_path / "token"
    path.write_text(scene["admin"] + "\n")
    path.chmod(0o600)
    assert cli("projects", "list", DSGEOREF_TOKEN_FILE=str(path)).code == 0
    path.chmod(0o644)
    loose = cli("projects", "list", "--lang", "en", DSGEOREF_TOKEN_FILE=str(path))
    assert loose.code == 3 and "0600" in loose.err
    path.chmod(0o600)
    both = cli("projects", "list", token=scene["admin"], DSGEOREF_TOKEN_FILE=str(path))
    assert both.code == 3


def test_epic_020_seguranca_the_token_never_shows_up(cli, scene):
    secret = scene["admin"]
    for argv in (["projects", "list"], ["jobs", "show", "nope"], ["admin", "governor", "--json"]):
        result = cli(*argv, token=secret)
        assert secret not in result.out and secret not in result.err


def test_epic_020_dominio_a_broken_configuration_is_exit_1_without_details(cli, scene, monkeypatch):
    dsn = os.environ["DSGEOREF_IDENTITY_DSN"]
    monkeypatch.setenv("DSGEOREF_IDENTITY_MODE", "production")  # the composition refuses it
    broken = cli("projects", "list", "--lang", "en", token=scene["admin"])
    assert broken.code == 1
    assert "configuration" in broken.err and dsn not in broken.err
