"""STORY-0058/0059: storage lifecycle and service integration for EPIC-012."""

import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest
from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import (
    create_development_app,
)
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.project_workspace.adapters.catalog.postgres import PostgresCatalogStore
from dsgeorref.contexts.project_workspace.domain.catalog.model import (
    CatalogError,
    encode_entry,
    object_locator,
)

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
_spec = importlib.util.spec_from_file_location(
    "administration_asgi",
    ROOT / "tests/backend/identity_access/administration/test_administration.py",
)
if "administration_asgi" not in sys.modules:
    _module = importlib.util.module_from_spec(_spec)
    sys.modules["administration_asgi"] = _module
    _spec.loader.exec_module(_module)
AsgiClient = sys.modules["administration_asgi"].AsgiClient
KEY = "workspace-key-000001"


def fails(code, call, *args, **kwargs):
    with pytest.raises((CatalogError, Denied)) as error:
        call(*args, **kwargs)
    assert error.value.code == code, error.value.code


def project(world, name="Levantamento 2026"):
    return world.runtime.projects.create(world.credential("admin"), f"proj-{name}-0000001", name)


def test_epic_012_armazenamento_roundtrip(world):
    w, ws = world, world.runtime.workspace
    created = project(w)
    w.member(created["id"], "editor", "editor")
    source = (w.root_path / "lote" / "cena.tif").read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    entry = encode_entry(w.root_id, "lote/cena.tif")

    asset = ws.register(w.credential("editor"), created["id"], KEY, entry, digest)
    assert (asset["state"], asset["sha256"], asset["display_name"]) == ("ready", digest, "cena.tif")
    stored = w.objects_dir / object_locator(digest)
    assert stored.read_bytes() == source and not stored.stat().st_mode & 0o222
    # Same key replays; another key for the same content and entry returns the same asset.
    assert (
        ws.register(w.credential("editor"), created["id"], KEY, entry, digest)["id"] == asset["id"]
    )
    again = ws.register(w.credential("editor"), created["id"], KEY + "-2", entry, None)
    assert again["id"] == asset["id"]
    fails("duplicate", ws.register, w.credential("editor"), created["id"], KEY, entry, None)
    assert w.sql("SELECT count(*) FROM workspace.objects") == [(1,)]
    # A wrong expected hash stores nothing new in the catalogue.
    fails(
        "hash_mismatch",
        ws.register,
        w.credential("editor"),
        created["id"],
        KEY + "-3",
        entry,
        "0" * 64,
    )
    assert w.sql("SELECT count(*) FROM workspace.assets") == [(1,)]
    assert ws.asset(w.credential("editor", browser=False), asset["id"])["sha256"] == digest
    assert list((w.objects_dir / "tmp").iterdir()) == []


def test_epic_012_armazenamento_recovery(world, monkeypatch):
    w, ws = world, world.runtime.workspace
    created = project(w)
    w.member(created["id"], "editor", "owner")
    entry = encode_entry(w.root_id, "lote/cena.tif")
    digest = hashlib.sha256((w.root_path / "lote" / "cena.tif").read_bytes()).hexdigest()
    store = ws.objects
    # 1. Crash after the object is durable but before the catalogue commit.
    original = PostgresCatalogStore.insert

    def crash(self, table, record):
        if table == "assets":
            raise CatalogError("authority_unavailable")
        return original(self, table, record)

    monkeypatch.setattr(PostgresCatalogStore, "insert", crash)
    fails(
        "authority_unavailable",
        ws.register,
        w.credential("editor"),
        created["id"],
        KEY,
        entry,
        None,
    )
    monkeypatch.setattr(PostgresCatalogStore, "insert", original)
    assert w.sql("SELECT count(*) FROM workspace.assets") == [(0,)]
    assert store.recover(set(), older_than=0)["orphans"] == [digest]
    # 2. The retry with the same key completes and adopts the existing object.
    asset = ws.register(w.credential("editor"), created["id"], KEY, entry, None)
    assert store.recover({digest}, older_than=0) == {
        "removed_tmp": [],
        "orphans": [],
        "missing": [],
    }
    # 3. An interrupted write leaves only a tmp file, which recovery sweeps.
    (w.objects_dir / "tmp" / "ingest-interrompido").write_bytes(b"parcial")
    assert store.recover({digest}, older_than=0)["removed_tmp"] == ["ingest-interrompido"]
    # 4. Lost or corrupted content is reported, never silently accepted.
    path = w.objects_dir / object_locator(digest)
    path.chmod(0o600)
    path.write_bytes(b"corrompido")
    assert store.recover({digest}, older_than=0)["missing"] == [digest]
    assert ws.asset(w.credential("editor"), asset["id"])["state"] == "ready"


def test_epic_012_integracao(development_env):
    w = development_env
    http = AsgiClient(create_development_app())

    def headers(who, key=None, **extra):
        issued = w.sessions[who]
        out = {
            "Cookie": f"dsgeorref_session={issued.secret}",
            "Origin": "https://localhost",
            "Sec-Fetch-Site": "same-origin",
            "X-CSRF-Token": issued.csrf,
            **extra,
        }
        return out | ({"Idempotency-Key": key} if key else {})

    # Everyone who has an account creates (Owner, 2026-12-26); it is private and the creator's.
    own = http.post("/api/v1/projects", json={"name": "Meu"}, headers=headers("estranho", KEY))
    assert own.status_code == 201
    assert {k: own.json()["data"][k] for k in ("visibility", "role", "defaults")} == {
        "visibility": "private",
        "role": "owner",
        "defaults": None,
    }
    mine = own.json()["data"]["projectId"]
    assert http.get(f"/api/v1/projects/{mine}", headers=headers("admin")).status_code == 403
    created = http.post(
        "/api/v1/projects",
        json={"name": "Bacia", "description": "Voo 3"},
        headers=headers("admin", KEY),
    )
    assert created.status_code == 201, created.body
    data = created.json()["data"]
    pid = data["projectId"]
    replay = http.post(
        "/api/v1/projects",
        json={"name": "Bacia", "description": "Voo 3"},
        headers=headers("admin", KEY),
    )
    assert replay.json()["data"]["projectId"] == pid
    assert http.get(f"/api/v1/projects/{pid}", headers=headers("admin")).status_code == 200
    # Membership through the existing BC-002 route now sees a real project authority.
    for who, role in (("editor", "editor"), ("leitor", "viewer")):
        added = http.post(
            f"/api/v1/projects/{pid}/members",
            json={"userId": str(w.accounts[who].id), "role": role},
            headers=headers("admin", f"member-{who}-000001"),
        )
        assert added.status_code == 201, added.body
    listed = http.get("/api/v1/projects", headers=headers("leitor")).json()
    assert [item["projectId"] for item in listed["items"]] == [pid]
    seen = http.get("/api/v1/projects", headers=headers("estranho")).json()["items"]
    assert [item["projectId"] for item in seen] == [mine]
    assert http.get(f"/api/v1/projects/{pid}", headers=headers("estranho")).status_code == 403

    patch = headers("admin", "patch-key-00000001", **{"If-Match": '"1"'})
    updated = http.request("PATCH", f"/api/v1/projects/{pid}", patch, {"name": "Bacia Norte"})
    assert updated.status_code == 200 and updated.json()["data"]["revision"] == 2
    stale = headers("admin", "patch-key-00000002", **{"If-Match": '"1"'})
    assert http.request("PATCH", f"/api/v1/projects/{pid}", stale, {"name": "X"}).status_code == 412
    assert (
        http.request(
            "PATCH",
            f"/api/v1/projects/{pid}",
            headers("editor", "patch-key-00000003", **{"If-Match": '"2"'}),
            {"name": "Y"},
        ).status_code
        == 403
    )

    # Browsing: administrators and editors; a viewer-only account is denied.
    roots = http.get("/api/v1/workspace/roots", headers=headers("editor")).json()["items"]
    assert roots == [
        {"rootId": str(w.root_id), "name": "acervo", "readOnly": True, "capabilities": ["browse"]}
    ]
    assert "host" not in str(roots) and str(w.root_path) not in str(roots)
    assert http.get("/api/v1/workspace/roots", headers=headers("leitor")).status_code == 403
    top = http.get(f"/api/v1/workspace/entries?rootId={w.root_id}", headers=headers("editor"))
    folder = top.json()["items"][0]
    files = http.get(
        f"/api/v1/workspace/entries?rootId={w.root_id}&parentId={folder['entryId']}",
        headers=headers("editor"),
    ).json()["items"]
    assert [(f["name"], f["kind"]) for f in files] == [("cena.tif", "file")]

    # Assets: editor registers, viewer reads, outsider is denied, problems are typed.
    body = {"workspaceEntryId": files[0]["entryId"]}
    asset = http.post(f"/api/v1/projects/{pid}/assets", json=body, headers=headers("editor", KEY))
    assert asset.status_code == 201, asset.body
    aid = asset.json()["data"]["assetId"]
    assert asset.json()["data"]["state"] == "ready"
    assert (
        http.post(
            f"/api/v1/projects/{pid}/assets", json=body, headers=headers("leitor", KEY)
        ).status_code
        == 403
    )
    assert http.get(f"/api/v1/assets/{aid}", headers=headers("leitor")).status_code == 200
    assert http.get(f"/api/v1/assets/{aid}", headers=headers("estranho")).status_code == 403
    forged = {"workspaceEntryId": encode_entry(w.root_id, "lote/cena.tif").replace("A", "B", 1)}
    bad = http.post(
        f"/api/v1/projects/{pid}/assets", json=forged, headers=headers("editor", "k" * 20)
    )
    assert (
        bad.status_code in {404, 422} and bad.headers["content-type"] == "application/problem+json"
    )
    no_csrf = headers("editor", "k" * 21)
    no_csrf.pop("X-CSRF-Token")
    assert (
        http.post(f"/api/v1/projects/{pid}/assets", json=body, headers=no_csrf).status_code == 403
    )


def test_a_project_is_opened_to_all_and_says_what_its_photos_are(development_env):
    w = development_env
    http = AsgiClient(create_development_app())

    def headers(who, key=None, **extra):
        issued = w.sessions[who]
        out = {"Cookie": f"dsgeorref_session={issued.secret}", "Origin": "https://localhost",
               "Sec-Fetch-Site": "same-origin", "X-CSRF-Token": issued.csrf, **extra}  # fmt: skip
        return out | ({"Idempotency-Key": key} if key else {})

    defaults = {"photoType": "ast10", "gsdMeters": 2.54, "decade": 1960}
    for wrong in (defaults | {"decade": 1965}, defaults | {"gsdMeters": 0}, {"decade": 1960}, []):
        body = {"name": "Voo", "defaults": wrong}
        refused = http.post("/api/v1/projects", json=body, headers=headers("editor", KEY))
        assert refused.status_code == 422, wrong
    made = http.post(
        "/api/v1/projects",
        json={"name": "Voo", "defaults": defaults},
        headers=headers("editor", KEY),
    ).json()["data"]
    assert made["defaults"] == defaults
    project = f"/api/v1/projects/{made['projectId']}"

    def access(who, visibility, members=(), key="access-key-0000001"):
        body = {"visibility": visibility, "members": list(members)}
        return http.request("PUT", f"{project}/access", headers(who, key), body)

    people = http.get("/api/v1/people", headers=headers("leitor")).json()["items"]
    assert {"userId", "displayName"} == set(people[0]) and len(people) == len(w.accounts)
    reader = {"userId": str(w.accounts["leitor"].id), "role": "viewer"}
    for who in ("admin", "leitor"):  # not theirs: neither seen nor changed, administrator or not
        assert http.get(project, headers=headers(who)).status_code == 403
        assert access(who, "public").status_code == 403
    done = access("editor", "private", [reader])
    assert done.status_code == 200 and done.json()["data"]["members"][0]["role"] == "viewer"
    assert http.get(project, headers=headers("leitor")).json()["data"]["role"] == "viewer"
    owner = {"userId": str(w.accounts["editor"].id), "role": "viewer"}
    nobody = {"userId": "00000000-0000-4000-8000-000000000000", "role": "viewer"}
    assert access("editor", "private", [owner], "access-key-0000002").status_code == 422
    assert access("editor", "private", [reader, reader], "access-key-0000003").status_code == 422
    assert access("editor", "private", [nobody], "access-key-0000004").status_code == 404
    kept = http.get(f"{project}/access", headers=headers("editor")).json()["data"]
    assert [m["userId"] for m in kept["members"]] == [reader["userId"]]

    # opened, and without anyone in the list: everybody reads it and nobody else changes it
    assert access("editor", "public", [], "access-key-0000005").status_code == 200
    for who in ("admin", "leitor", "estranho"):
        found = http.get(project, headers=headers(who)).json()["data"]
        assert (found["visibility"], found["role"]) == ("public", "viewer")
        listed = http.get("/api/v1/projects", headers=headers(who)).json()["items"]
        assert found["projectId"] in [p["projectId"] for p in listed]
        assert http.get(f"{project}/access", headers=headers(who)).status_code == 403
        patch = headers(who, "patch-key-00000001", **{"If-Match": '"1"'})
        assert http.request("PATCH", project, patch, {"name": "X"}).status_code == 403
    assert access("editor", "private", [], "access-key-0000006").status_code == 200
    assert http.get(project, headers=headers("leitor")).status_code == 403
