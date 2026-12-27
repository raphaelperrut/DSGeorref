"""Browsing folders where one cannot be opened relative to another, as in Windows (EPIC-033)."""

import stat
import uuid
from types import SimpleNamespace

import pytest
from dsgeorref.contexts.project_workspace.adapters.catalog import filesystem, walking
from dsgeorref.contexts.project_workspace.domain.catalog.model import (
    CatalogError,
    encode_entry,
    host_parts,
)

ROOT = uuid.uuid4()


@pytest.fixture(params=(True, False), ids=("openat", "windows"))
def shelf(request, tmp_path, monkeypatch):
    monkeypatch.setattr(filesystem, "RELATIVE", request.param)
    (tmp_path / "fotos/voo 1").mkdir(parents=True)
    (tmp_path / "fotos/voo 1/f1.tif").write_bytes(b"foto")
    (tmp_path / "fora").mkdir()
    (tmp_path / "fotos/atalho").symlink_to(tmp_path / "fora")
    return tmp_path / "fotos"


def test_directory_picker_path_traversal_symlink_escape(shelf):
    found = filesystem.children(ROOT, str(shelf), None)
    assert [(e.name, e.kind) for e in found] == [("voo 1", "directory")]
    inside = filesystem.children(ROOT, str(shelf), found[0].entry_id)
    assert [(e.name, e.kind, e.size_bytes) for e in inside] == [("f1.tif", "file", 4)]
    assert filesystem.entry(ROOT, str(shelf), inside[0].entry_id).parent_id == found[0].entry_id
    with filesystem.source(ROOT, str(shelf), inside[0].entry_id) as handle:
        assert handle.read() == b"foto"
    for name in ("atalho", "voo 1/nada", "voo 1/f1.tif/x", "voo 1/f1.tif:oculto", "nul", "voo 1."):
        with pytest.raises(CatalogError, match="entry_not_found"):
            filesystem.children(ROOT, str(shelf), encode_entry(ROOT, name))
    for name in ("..", "voo 1/../..", "/etc", "..\\fora"):
        with pytest.raises(CatalogError, match="invalid_entry"):
            encode_entry(ROOT, name)
    with pytest.raises(CatalogError, match="root_not_found"):
        filesystem.children(ROOT, str(shelf / "nada"), None)


def test_what_windows_hides_or_redirects_is_told_by_its_attributes():
    def info(mode=stat.S_IFDIR, attributes=0):
        return SimpleNamespace(st_mode=mode, st_file_attributes=attributes)

    assert walking.leads_away(info(attributes=0x410)) and not walking.leads_away(info())
    assert walking.kept_from_view(info(attributes=0x6)) and not walking.kept_from_view(info())
    assert [n for n in ("CON", "com1.txt", "a?b", "x ", "console") if not walking.safe_name(n)] == [
        "CON", "com1.txt", "a?b", "x ",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("root", "typed", "inside"),
    (
        ("E:\\", r"E:\fotos\voo 1", "fotos/voo 1"),
        ("E:\\", '"e:/fotos/"', "fotos"),
        ("E:\\", "E:\\", ""),
        ("E:\\", r"C:\fotos", None),
        ("E:\\", r"E:\fotos\..\segredo", None),
        ("E:\\", "fotos", None),
        ("E:\\", r"\\servidor\fotos", None),
        ("/dados", "/dados/voo", "voo"),
        ("/dados", "/dados2", None),
    ),
)
def test_a_typed_address_is_read_as_the_system_of_the_folder_writes_it(root, typed, inside):
    assert host_parts(root, typed) == inside
