"""STORY-0060 / #136: security, concurrency and recovery for EPIC-012."""

import hashlib
import io
import os
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.project_workspace.domain.catalog.model import (
    CatalogError,
    encode_entry,
    object_locator,
)


def fails(code, call, *args, **kwargs):
    with pytest.raises((CatalogError, Denied)) as error:
        call(*args, **kwargs)
    assert error.value.code == code, error.value.code


def setup_project(w, role="editor"):
    project = w.runtime.projects.create(w.credential("admin"), "projeto-seguranca-001", "Seg")
    w.member(project["id"], "editor", role)
    return project["id"]


def counts(w):
    return w.sql(
        "SELECT (SELECT count(*) FROM workspace.assets), (SELECT count(*) FROM workspace.objects)"
    )[0]


def test_epic_012_resiliencia(world, monkeypatch):
    """Symlink swaps, revoked access mid-upload, interrupted writes and contention."""
    w, ws = world, world.runtime.workspace
    pid = setup_project(w)
    entry = encode_entry(w.root_id, "lote/cena.tif")
    outside = w.root_path.parent / "fora"
    (outside / "lote").mkdir(parents=True)
    (outside / "lote" / "cena.tif").write_bytes(b"segredo fora da raiz")

    # 1. TOCTOU: the directory listed earlier becomes a symlink before the read.
    shutil.move(str(w.root_path / "lote"), str(w.root_path / "lote-original"))
    os.symlink(outside / "lote", w.root_path / "lote")
    fails("entry_not_found", ws.register, w.credential("editor"), pid, "k" * 20, entry, None)
    assert counts(w) == (0, 0)
    os.unlink(w.root_path / "lote")
    shutil.move(str(w.root_path / "lote-original"), str(w.root_path / "lote"))

    # 2. The registered root itself replaced by a symlink is refused.
    shutil.move(str(w.root_path), str(w.root_path) + "-real")
    os.symlink(str(w.root_path) + "-real", w.root_path)
    fails("root_not_found", ws.register, w.credential("editor"), pid, "k" * 21, entry, None)
    os.unlink(w.root_path)
    shutil.move(str(w.root_path) + "-real", str(w.root_path))

    # 3. Access revoked while the content is being copied: nothing is catalogued.
    store, original_put = ws.objects, type(ws.objects).put

    def revoke_during_copy(self, source):
        stored = original_put(self, source)
        w.sql("DELETE FROM identity.memberships WHERE account_id=%s", (w.accounts["editor"].id,))
        return stored

    monkeypatch.setattr(type(store), "put", revoke_during_copy)
    fails("forbidden", ws.register, w.credential("editor"), pid, "k" * 22, entry, None)
    monkeypatch.setattr(type(store), "put", original_put)
    assert counts(w)[0] == 0
    w.member(pid, "editor", "editor")

    # 4. A read that breaks mid-stream leaves no object and no temporary file.
    class Broken(io.RawIOBase):
        def __init__(self):
            self.calls = 0

        def readable(self):
            return True

        def readinto(self, buffer):
            self.calls += 1
            if self.calls > 2:
                raise OSError("disco removido")
            buffer[:4] = b"meio"
            return 4

    fails("authority_unavailable", store.put, io.BufferedReader(Broken()))
    assert list((w.objects_dir / "tmp").iterdir()) == []

    # 5. Contention: eight concurrent registrations converge to one asset and one object.
    def register(index):
        key = "k" * 20 if index % 2 else f"concorrente-{index:08d}"
        try:
            return ws.register(w.credential("editor"), pid, key, entry, None)["id"]
        except (CatalogError, Denied) as error:
            return error.code

    with ThreadPoolExecutor(8) as pool:
        outcomes = list(pool.map(register, range(8)))
    assert len({outcome for outcome in outcomes if not isinstance(outcome, str)}) == 1, outcomes
    assert all(not isinstance(outcome, str) for outcome in outcomes), outcomes
    assert counts(w) == (1, 1)
    digest = hashlib.sha256((w.root_path / "lote" / "cena.tif").read_bytes()).hexdigest()
    assert (w.objects_dir / object_locator(digest)).is_file()
    assert store.recover({digest}, older_than=0) == {
        "removed_tmp": [],
        "orphans": [],
        "missing": [],
    }


def test_special_files_and_names_do_not_hang_or_escape(world):
    w, ws = world, world.runtime.workspace
    pid = setup_project(w)
    os.mkfifo(w.root_path / "lote" / "fila")
    (w.root_path / "lote" / "nome com espaço e acentuação.tif").write_bytes(b"x")
    (w.root_path / "lote" / "linha\nquebrada.tif").write_bytes(b"y")
    listed = {
        e.name: e
        for e in ws.entries(
            w.credential("editor", browser=False),
            w.root_id,
            encode_entry(w.root_id, "lote"),
            None,
            50,
        )[0]
    }
    assert "fila" not in listed
    assert {"nome com espaço e acentuação.tif", "linha\nquebrada.tif"} <= set(listed)
    asset = ws.register(
        w.credential("editor"), pid, "k" * 30, listed["linha\nquebrada.tif"].entry_id, None
    )
    assert asset["display_name"] == "linha\nquebrada.tif"
    fails(
        "entry_not_found",
        ws.register,
        w.credential("editor"),
        pid,
        "k" * 31,
        encode_entry(w.root_id, "lote/fila"),
        None,
    )
    fails(
        "invalid_entry",
        ws.register,
        w.credential("editor"),
        pid,
        "k" * 32,
        encode_entry(w.root_id, "lote"),
        None,
    )


def test_cross_project_and_role_boundaries(world):
    w, ws, projects = world, world.runtime.workspace, world.runtime.projects
    pid = setup_project(w, role="viewer")
    other = projects.create(w.credential("admin"), "projeto-seguranca-002", "Outro")["id"]
    entry = encode_entry(w.root_id, "lote/cena.tif")
    # A viewer reads but neither registers nor browses; no administrator bypass inside projects.
    fails("forbidden", ws.register, w.credential("editor"), pid, "k" * 20, entry, None)
    fails("forbidden", ws.roots, w.credential("editor", browser=False))
    w.sql(
        "DELETE FROM identity.memberships WHERE account_id=%s AND project_id=%s",
        (w.accounts["admin"].id, other),
    )
    fails("forbidden", projects.get, w.credential("admin", browser=False), other)
    # An asset id from another project does not leak through a project the caller can read.
    w.member(other, "estranho", "owner")
    asset = ws.register(w.credential("estranho"), other, "k" * 40, entry, None)
    fails("forbidden", ws.asset, w.credential("editor", browser=False), asset["id"])


def test_concurrent_project_creation_is_idempotent(world):
    w = world

    def create(_):
        try:
            return w.runtime.projects.create(w.credential("admin"), "mesma-chave-0000001", "Bacia")[
                "id"
            ]
        except (CatalogError, Denied) as error:
            return error.code

    with ThreadPoolExecutor(8) as pool:
        outcomes = list(pool.map(create, range(8)))
    assert all(not isinstance(outcome, str) for outcome in outcomes), outcomes
    assert len(set(outcomes)) == 1
    assert w.sql("SELECT count(*) FROM workspace.projects") == [(1,)]
    assert w.sql(
        "SELECT count(*) FROM identity.memberships WHERE project_id=%s", (outcomes[0],)
    ) == [(1,)]
