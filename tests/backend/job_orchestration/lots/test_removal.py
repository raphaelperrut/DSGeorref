"""Deleting a lot, and how far its search is (EPIC-113 Lote 6, ADR-084)."""

import json
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate
from dsgeorref.contexts.job_orchestration.adapters.lots.removing import measure, remove
from dsgeorref.contexts.job_orchestration.adapters.lots.searching import search
from dsgeorref.contexts.job_orchestration.application.lots.removal import Removal
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError


@pytest.fixture
def removal(desk):
    desk.access.may[desk.raphael, desk.project].add("lot:delete")
    return Removal(desk.uow, desk.access, measure, remove)


def _row(desk, lot):
    with desk.uow() as store:
        return store.get(lot)


def _made(desk, state="cancelled", **changed):
    """A lot that stopped, with the folder the system made for it."""
    row = _row(desk, desk.create(**changed)["id"])
    folder = desk.around.output / "projeto-1" / row["name"].replace(" ", "_")
    (folder / "onde").mkdir(parents=True)
    order = {"Saida": str(folder), "Lote": f"lote-{row['id'].hex[-12:]}"}
    (folder / "pedido.json").write_text(json.dumps(order), encoding="utf-8")
    (folder / "onde/mosaico.tif").write_bytes(b"x" * 1000)
    os.link(folder / "onde/mosaico.tif", folder / "mesma.tif")
    with desk.uow() as store:
        ended = {"state": state, "finished_at": store.now(), "output_path": str(folder)}
        if state != "cancelled":
            ended["started_at"] = store.now()
        store.update(store.get(row["id"], lock=True), ended)
    return row["id"], folder


def test_a_deleted_lot_leaves_the_screens_and_its_name_is_free(desk, removal):
    lot, folder = _made(desk)
    told = removal.files(desk.raphael, lot)
    size = 1000 + (folder / "pedido.json").stat().st_size
    assert told == {
        "path": str(folder),
        "bytes": size,
        "kept": 0,
    }  # a file with two names counts once
    assert removal.lot(desk.raphael, lot, files=False)
    assert folder.is_dir()  # the person did not ask for the files
    with desk.uow() as store:
        assert store.get(lot) is None and store.of_project(desk.project) == []
    for again in (lambda: removal.lot(desk.raphael, lot, files=True),
                  lambda: removal.files(desk.raphael, lot)):  # fmt: skip
        with pytest.raises(LotError, match="lot_not_found"):
            again()
    desk.create()  # the same name again
    with psycopg.connect(desk.dsn) as c, pytest.raises(psycopg.Error):
        c.execute("UPDATE jobs.lots SET deleted_at = NULL WHERE id = %s", (lot,))
    with pytest.raises(Exception, match="deleted"):
        migrate(desk.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "downgrade")


def test_the_files_go_when_asked_and_the_photographs_never(desk, removal):
    lot, folder = _made(desk)
    size = measure(str(folder))
    kept = desk.around.root / "cena-guardada.tif"  # a scene kept for the next lots (ADR-093)
    kept.write_bytes(b"x" * 1000)
    (folder / "cena.tif").hardlink_to(kept)
    assert measure(str(folder)) == (size[0], 1000)  # it does not come back with the folder
    assert removal.lot(desk.raphael, lot, files=True)
    assert not folder.parent.exists() and kept.stat().st_size == 1000
    assert not folder.parent.exists() and (desk.around.root / "fotos/f0.TIF").exists()

    lot, folder = _made(desk, name="Lote 2")
    row = _row(desk, lot)
    assert not remove(row, [str(folder / "onde")])  # photographs of another lot are inside
    (folder / "pedido.json").write_text('{"Saida": "outra", "Lote": "outro"}')
    assert not removal.lot(desk.raphael, lot, files=True)  # not a folder made for this lot
    assert (folder / "onde/mosaico.tif").exists()
    order = {"Saida": str(folder), "Lote": f"lote-{lot.hex[-12:]}", "Importado": True}
    (folder / "pedido.json").write_text(json.dumps(order))  # brought from outside (ADR-091)
    assert measure(str(folder)) is None and not remove(row, [])
    brought, folder = _made(desk, name="Lote 3")
    (folder / "pedido.json").write_text(json.dumps(order))
    assert removal.files(desk.raphael, brought) == {"path": None, "bytes": 0, "kept": 0}
    assert remove({**row, "output_path": None}, []) and measure(None) == (0, 0)


def test_only_a_stopped_lot_and_only_by_who_changes_the_project(desk, removal):
    lot = desk.create()["id"]
    with pytest.raises(LotError, match="lots_in_progress"):
        removal.lot(desk.raphael, lot, files=False)
    desk.access.may[desk.ana, desk.project] = {"lot:read"}
    for asked in (removal.files, lambda *who: removal.lot(*who, files=False)):
        with pytest.raises(Denied):
            asked(desk.ana, lot)
        with pytest.raises(LotError, match="lot_not_found"):
            asked(desk.raphael, uuid.uuid4())


def test_a_project_only_leaves_when_none_of_its_lots_is_waiting(desk, removal):
    first, folder = _made(desk)
    second = desk.create(name="Lote 2")["id"]
    with pytest.raises(LotError, match="lots_in_progress"):
        removal.project(desk.project, desk.raphael, True)
    assert _row(desk, first) is not None and folder.exists()  # nothing was deleted halfway
    desk.lots.cancel(desk.raphael, second, uuid.uuid4().hex)
    assert removal.project(desk.project, desk.raphael, True) and not folder.exists()
    with desk.uow() as store:
        assert store.of_project(desk.project) == []


GRID = {"1": (-100, -30), "2": (-99, -30), "3": (-98, -30), "9": (-80, -10)}


def _seen(folder: Path, name: str, *rows):
    path = folder / "onde/buscas" / name / "cache/passo-1.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = "".join(json.dumps({"mi": mi, "inliers": n}) + "\n" for mi, n in rows)
    path.write_text(lines + '{"mi": "9", "inl')  # the line being written


def test_the_search_is_told_sheet_by_sheet_while_it_runs(tmp_path):
    assert search(tmp_path, GRID, []) is None
    _seen(tmp_path, "grupo-1-brasil")
    assert search(tmp_path, GRID, []) == {
        "cells": [[-100, -30, -1], [-99, -30, -1], [-98, -30, -1], [-80, -10, -1]],
        "sheets": ["1", "2", "3", "9"], "seen": 0, "total": 4, "best": None,
    }  # fmt: skip
    _seen(tmp_path, "grupo-1-brasil", ("1", 0), ("2", 38))
    _seen(tmp_path, "grupo-2-perto-de-grupo-1", ("1", 90))  # the country is what is shown
    told = search(tmp_path, GRID, [])
    assert told["seen"] == 2 and told["best"] == {"sheet": "2", "points": 38}
    assert [cell[2] for cell in told["cells"]] == [0, 38, -1, -1]


def test_the_search_around_a_region_shows_only_its_sheets(tmp_path):
    _seen(tmp_path, "grupo-1", ("1", 5))
    assert search(tmp_path, GRID, ["2"])["sheets"] == ["1", "2", "3"]
    (tmp_path / "onde/buscas-na-regiao").mkdir()  # not there: the whole country after it
    assert search(tmp_path, GRID, ["2"])["total"] == 4
