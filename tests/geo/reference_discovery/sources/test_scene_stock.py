"""EPIC-061 Lote 2 (ADR-093 D4, D5, REQ-CAC-001): who uses each scene kept, and how one leaves."""

import io
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import rasterio
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search import stock
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.stock import Stock
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.storing import SceneStore
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.indexing import file_sha256
from rasterio.transform import from_bounds
from test_reference_search import ROOT

RIGHTS = {"license": "livre", "redistribution": "allowed", "attribution": "INPE",
          "commercial_use": "allowed", "share_alike": False, "cache": "allowed",
          "transformation": "allowed", "valid_until": "2999-01-01"}  # fmt: skip


class Disk:
    """Lots that downloaded scenes, as the real ones are on the disk."""

    def __init__(self, root: Path) -> None:
        self.root, self.store = root, root / "cenas-guardadas"

    def lot(self, name: str) -> Path:
        folder = self.root / "projeto" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "pedido.json").write_text(json.dumps({"Lote": name}), "utf-8")
        return folder

    def scene(self, lot: str, scene: str, body: bytes = b"", when: str = "", **rights: Any) -> Path:
        """`lot` has the scene, kept as its download keeps it."""
        path = self.lot(lot) / "cbers/cenas" / scene / f"{scene}_BAND0.tif"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body or scene.encode() * 100)
        about = {"url": f"https://data.inpe.br/{scene}/{path.name}", "file": path.name,
                 "scene_id": scene, "source_id": "cbers4a-wpm-pan", "provider_id": "inpe-bdc",
                 "class_id": "cbers4a-wpm-l4-pan"}  # fmt: skip
        assert SceneStore(self.store, lot).keep(path, about, RIGHTS | rights, file_sha256(path))
        if when:
            for use in self.store.glob(f"usos/{file_sha256(path)[0]}/*.json"):
                told = json.loads(use.read_text("utf-8")) | {"at": f"{when}T00:00:00+00:00"}
                use.write_text(json.dumps(told), "utf-8")
        return path

    def names(self) -> list[str]:
        return [s.scene_id for s in Stock(self.store).scenes()]


@pytest.fixture
def disk(tmp_path: Path) -> Disk:
    return Disk(tmp_path / "saida")


def _free(store: Path, wanted: int, *more: str) -> tuple[int, dict[str, Any]]:
    out = io.StringIO()
    argv = ["ops", "scene-store-free", str(store), "--bytes", str(wanted), *more]
    code = cli.main(argv, env={}, out=out)
    return code, json.loads(out.getvalue())


def test_content_addressed_cache_license_retention_lineage_gc(disk: Disk) -> None:
    """REQ-CAC-001: kept by content and once, only what the licence lets, known by the lots that
    use it, and never leaving by itself while one of them exists."""
    one = disk.scene("lote-a", "CENA_A")
    other = disk.scene("lote-b", "CENA_A")
    assert one.samefile(other)  # the same content, once
    sha256, size = file_sha256(one)
    (kept,) = (disk.store / "arquivos").glob("*/*")
    assert kept.parent.name == sha256
    refused = {"url": "https://x/y.tif", "file": "y.tif"}
    assert not SceneStore(disk.store).keep(one, refused, {"cache": "forbidden"}, (sha256, size))

    (scene,) = Stock(disk.store).scenes()
    assert sorted(scene.lots.values()) == ["lote-a", "lote-b"] and not scene.idle
    shutil.rmtree(disk.lot("lote-a"))
    assert _free(disk.store, 1)[1] == {"ok": True, "freed_bytes": 0, "scenes": []}
    shutil.rmtree(disk.lot("lote-b"))  # the last lot that used it
    code, report = _free(disk.store, 1)
    assert code == 0 and report == {"ok": True, "freed_bytes": size, "scenes": ["CENA_A"]}
    assert not [p for p in disk.store.rglob("*") if p.is_file()]


def test_a_lot_that_lost_the_file_moved_or_is_unknown_still_counts(
    disk: Disk, tmp_path: Path
) -> None:
    path = disk.scene("lote-a", "CENA_A")
    path.unlink()  # the files of the processing were cleaned; the lot is there
    (scene,) = Stock(disk.store).scenes()
    assert list(scene.lots.values()) == ["lote-a"]
    path = disk.scene("lote-b", "CENA_B")
    moved = tmp_path / "outro lugar"
    disk.lot("lote-b").rename(moved)
    found = {s.scene_id: s for s in Stock(disk.store).scenes()}
    assert found["CENA_B"].lots == {} and not found["CENA_B"].idle  # somebody has it
    told = {s.scene_id: s for s in Stock(disk.store, {"lote-b": moved}).scenes()}
    assert told["CENA_B"].lots == {str(moved): "lote-b"} and not told["CENA_B"].elsewhere
    assert _free(disk.store, 10**9)[1]["scenes"] == []


def test_what_leaves_first_and_no_more_than_needed(disk: Disk) -> None:
    for scene, when, more in (
        ("RECENTE", "2027-01-03", {}), ("ANTIGA", "2026-01-01", {}), ("MEIO", "2026-06-01", {}),
        ("VENCIDA", "2027-01-04", {"valid_until": "2026-01-01"}),
    ):  # fmt: skip
        disk.scene("lote-a", scene, scene[:1].encode() * 100, when, **more)
    shutil.rmtree(disk.lot("lote-a"))
    assert [s.scene_id for s in Stock(disk.store).idle()] == [
        "VENCIDA", "ANTIGA", "MEIO", "RECENTE"]  # fmt: skip
    assert _free(disk.store, 150)[1]["scenes"] == ["VENCIDA", "ANTIGA"]
    assert disk.names() == ["MEIO", "RECENTE"]
    assert _free(disk.store, 1, "--disk", "/proc")[1]["freed_bytes"] == 0  # another disk
    assert _free(disk.store / "nada", 1) == (0, {"ok": True, "freed_bytes": 0, "scenes": []})
    assert _free(disk.store, 0)[0] == 1


def test_by_order_a_scene_leaves_its_lots_too_and_nothing_else_does(disk: Disk) -> None:
    one, other = disk.scene("lote-a", "CENA_A"), disk.scene("lote-b", "CENA_A")
    twice = disk.lot("lote-a") / "cascata-2/rodada-1/cenas" / one.name
    twice.parent.mkdir(parents=True)
    os.link(one, twice)
    own = disk.lot("lote-b") / "entrega" / one.name  # the same name, and not the same file
    own.parent.mkdir()
    own.write_bytes(b"resultado")
    kept = disk.scene("lote-a", "CENA_B")
    found = Stock(disk.store)
    scene = next(s for s in found.scenes() if s.scene_id == "CENA_A")
    assert scene.size == one.stat().st_size and not scene.elsewhere
    assert found.drop(scene) == (scene.size, False)
    assert not any(p.exists() for p in (one, other, twice))
    assert own.read_bytes() == b"resultado" and kept.exists() and disk.names() == ["CENA_B"]


def test_a_file_that_is_open_leaves_everything_as_it_agrees(
    disk: Disk, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = disk.scene("lote-a", "CENA_A")
    (scene,) = Stock(disk.store).scenes()
    real = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self == path:
            raise PermissionError("aberto")
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    assert Stock(disk.store).drop(scene) == (0, True)
    assert disk.names() == ["CENA_A"] and path.exists()


def test_the_folder_of_the_lot_is_found_from_each_place_of_a_scene() -> None:
    lot = Path("/saida/projeto/Lote_1")
    for place in ("cbers/cenas/CENA/x.tif", "cbers/cenas/x.tif", "cascata/rodada-1/cenas/x.tif",
                  "cascata-2/rodada-3/cenas/x.tif"):  # fmt: skip
        assert stock._lot_of(lot / place) == lot


def test_content_that_two_scenes_share_stays_with_the_other(disk: Disk) -> None:
    disk.scene("lote-a", "CENA_A", b"igual")
    path = disk.scene("lote-a", "CENA_B", b"igual")
    scene = next(s for s in Stock(disk.store).scenes() if s.scene_id == "CENA_A")
    assert Stock(disk.store).drop(scene) == (0, False)
    assert disk.names() == ["CENA_B"] and path.stat().st_nlink > 1


def test_files_without_a_record_leave_after_a_day(disk: Disk) -> None:
    path = disk.scene("lote-a", "CENA_A", b"velha")
    old = disk.store / "arquivos" / file_sha256(path)[0]
    path.unlink()
    disk.scene("lote-a", "CENA_A", b"nova da mesma")  # the address gives another file now
    shutil.rmtree(disk.lot("lote-a"))
    assert old.is_dir() and Stock(disk.store)._sweep() == 0  # it may be a download in progress
    past = time.time() - 2 * stock.ORPHAN_S
    for p in (*old.iterdir(), old):
        os.utime(p, (past, past))
    assert Stock(disk.store)._sweep() == len(b"velha") and not old.exists()
    assert disk.names() == ["CENA_A"]


def test_a_scene_already_kept_is_not_asked_of_the_disk_again(disk: Disk, tmp_path: Path) -> None:
    west, south, east, north = -49.5, -17.6, -48.5, -16.8
    image = tmp_path / "cena.tif"
    grid = {"crs": "EPSG:4326", "transform": from_bounds(west, south, east, north, 20, 16)}
    with rasterio.open(image, "w", driver="GTiff", width=20, height=16, count=1, dtype="uint8",
                       **grid) as out:  # fmt: skip
        out.write(np.ones((1, 16, 20), "uint8"))
    disk.scene("lote-a", "CENA_A", image.read_bytes())
    ((w, s, e, n),) = stock.grounds(disk.store)
    assert west < w < -49 < e < east and south < s < -17.2 < n < north
    photos = tmp_path / "fotos"
    photos.mkdir()
    shutil.copy(image, photos / "a.tif")
    shutil.copy(image, photos / "b.tif")

    def asked(places: list[tuple[str, float, float]], *more: str) -> dict[str, Any]:
        rows = [{"name": name, "longitude": x, "latitude": y} for name, x, y in places]
        positions = tmp_path / "posicoes.json"
        positions.write_text(json.dumps({"photos": rows}), "utf-8")
        out = io.StringIO()
        argv = ["ops", "lot-preflight", str(photos), "--profile",
                str(ROOT / "infra/mosaic-profiles/orcamento-0.2.0.json"), "--scenes",
                str(tmp_path / "novo/cbers"), "--positions", str(positions), *more]  # fmt: skip
        assert cli.main(argv, env={}, out=out) in (0, 3)
        (found,) = [i for d in json.loads(out.getvalue())["disks"] for i in d["items"]]
        return dict(found)

    store = ("--store", str(disk.store))
    here, far = ("a", -49.0, -17.2), ("b", -40.0, -5.0)
    alone = asked([here])
    assert asked([here], *store) == alone | {"likely_bytes": 0}  # the worst case stays
    both = asked([here, far])
    assert both["likely_bytes"] == 2 * alone["likely_bytes"]
    assert asked([here, far], *store)["likely_bytes"] == alone["likely_bytes"]
    assert asked([here], "--store", str(tmp_path / "nenhuma")) == alone
