"""The folder a lot ends with (EPIC-113 Lote 6, ADR-084): every photo, with its file and its
original, and why the others have none."""

import csv
import io
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.result_reporting.adapters.lot.originals import originals
from dsgeorref.contexts.result_reporting.domain.lot.photos import REASONS, Original
from test_lot_packages import CONTRACT, _json, _run
from test_lot_packages import delivery as delivery
from test_lot_readme import _write
from test_lot_readme import lot as lot


def _verdict(found: str, inliers: int, p50: float | None) -> dict[str, Any]:
    return {
        "verdict": found,
        "hard_gates": [{"name": "min_inliers", "value": inliers}],
        "metrics": {} if p50 is None else {"transfer_error_p50_m": {"value": p50}},
    }


@pytest.fixture
def whole(delivery: dict[str, Path], tmp_path: Path) -> dict[str, Path]:
    """Two delivered, one rejected twice, one never placed; and the folder they came from."""
    came = tmp_path / "voo 1"
    came.mkdir()
    for name in ("foto-a.tif", "foto-b.TIF", "foto-c.tif", "foto-d.tiff", "leia.txt"):
        (came / name).write_bytes(b"x")
    manifest = _json(delivery["manifest"])
    manifest["pairs"].append(
        {"pair_id": "c-tm", "target_asset_id": "foto-c", "reference_asset_id": "cena"}
    )
    _write(delivery["manifest"], manifest)
    cascade = delivery["cascade"]
    _write(cascade / "rodada-0/vereditos/c-tm.json", _verdict("rejected", 3, None))
    _write(cascade / "rodada-0/vereditos-loftr/c-tm.json", _verdict("reviewable", 16, 41.5))
    place = {"name": "foto-c", "longitude": -49.0, "latitude": -17.3, "turn_deg": 8.0}
    found = _write(tmp_path / "posicoes.json", {"photos": [place], "without_position": ["foto-d"]})
    return delivery | {"came": came, "positions": found, "out": tmp_path / "Lote_1"}


def _output(lot: dict[str, Path], *more: str) -> tuple[dict[str, Any], int]:
    return _run(lot, "--package", "entrega", "--folder-name", "entrega", "--photos",
                str(lot["came"]), "--positions", str(lot["positions"]), *more)  # fmt: skip


def test_every_photo_is_told_with_its_file_and_its_original(whole: dict[str, Path]) -> None:
    said, code = _output(whole)
    folder = whole["out"] / "entrega"
    assert code == 0 and [p["path"] for p in said["packages"]] == [str(folder)], said
    told = _json(folder / "fotos.json")
    jsonschema.validate(told, _json(CONTRACT / "lot-photos.schema.json"))
    assert told["summary"] == {"photos": 4, "georeferenced": 2, "not_georeferenced": 2,
                               "refused": 0}  # fmt: skip
    photos = {p["name"]: p for p in told["photos"]}
    for row in photos.values():  # both addresses open
        assert Path(row["original"]["path"]).is_file()
        if row["georeferenced"]:
            assert Path(row["georeferenced"]["path"]).is_file()
            assert (folder / row["georeferenced"]["file"]).is_file()
    assert photos["foto-b"]["original"]["file"] == "foto-b.TIF"
    assert photos["foto-c"]["reason"]["code"] == "reviewable"  # the best it got
    assert photos["foto-d"]["reason"] == {"code": "without_place",
                                          "text": REASONS["without_place"]}  # fmt: skip
    text = (folder / "fotos.csv").read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text), delimiter=";"))
    assert [r["Situação"] for r in rows].count("sem georreferência") == 2
    assert rows[2]["Latitude"] == "-17,3" and rows[2]["Endereço do georreferenciado"] == ""

    alone = {p.stem: _json(p) for p in (folder / "sem-georreferencia").iterdir()}
    assert set(alone) == {"foto-c", "foto-d"}
    for document in alone.values():
        jsonschema.validate(document, _json(CONTRACT / "lot-photo-undelivered.schema.json"))
    tries = alone["foto-c"]["tries"]
    assert sorted((t["verdict"], t["inliers"], t["p50_m"]) for t in tries) == [
        ("rejected", 3, None), ("reviewable", 16, 41.5)]  # fmt: skip
    assert {t["reference"] for t in tries} == {"LT05_1984"} and alone["foto-d"]["tries"] == []


def test_the_folder_of_someone_else_is_not_touched_and_what_a_person_put_stays(
    whole: dict[str, Path],
) -> None:
    folder = whole["out"] / "entrega"
    (folder / "minhas").mkdir(parents=True)
    (folder / "minhas/nota.txt").write_text("minha")
    said, code = _output(whole)
    assert code == 3 and "não foi feita pelo sistema" in said["packages"][0]["why"]
    assert [p.name for p in folder.iterdir()] == ["minhas"]
    (folder / "minhas/nota.txt").rename(whole["out"] / "nota.txt")
    (folder / "minhas").rmdir()
    folder.rmdir()
    assert _output(whole)[1] == 0
    (folder / "nota.txt").write_text("minha")
    manifest = _json(whole["manifest"])  # the lot is told in another way: the folder is made again
    manifest["sources"][0]["rights"]["license"] = "CC0-1.0"
    _write(whole["manifest"], manifest)
    assert _output(whole)[0]["packages"][0]["status"] == "made"
    assert (folder / "nota.txt").read_text() == "minha" and (folder / "fotos.csv").is_file()


def test_the_images_in_metres_may_have_left(whole: dict[str, Path]) -> None:
    for path in whole["final"].glob("*_31982*.tif"):
        path.unlink()
    assert _output(whole)[1] == 0


def test_without_the_folder_the_manifests_say_where_the_photos_were(
    whole: dict[str, Path], tmp_path: Path
) -> None:
    options = {"manifests": [whole["manifest"]], "positions": whole["positions"], "root": tmp_path,
               "photos": tmp_path / "saiu"}  # fmt: skip
    found = {o.name: o for o in originals(whole["cascade"], {"foto-a", "foto-b"}, options)}
    assert found["foto-a"].path == str(tmp_path / "fotos/foto-a.tif")
    assert found["foto-d"].path is None and found["foto-d"].reason == "without_place"


def test_the_reason_is_the_best_a_photo_got() -> None:
    place = {"longitude": 0.0, "latitude": 0.0, "turn_deg": 0.0}

    def reason(*verdicts: str) -> str:
        return Original("x", place=place, tries=[{"verdict": v} for v in verdicts]).reason

    assert reason() == "not_tried" and reason("rejected", "invalid") == "rejected"
    assert reason("reviewable", "rejected") == "reviewable"
    assert reason("reviewable", "accepted") == "does_not_fit"
    json.dumps(REASONS)


def test_a_refused_photo_leaves_the_georeferenced_ones_and_nothing_is_deleted(
    whole: dict[str, Path], tmp_path: Path
) -> None:
    final, folder = whole["final"], whole["out"] / "entrega"
    before = {p: p.read_bytes() for p in final.rglob("*") if p.is_file()}
    _output(whole)
    image = (folder / "georreferenciadas/foto-b_georref_epsg_4674.tif").read_bytes()
    decided = {"decision": "refused", "by": "Ana Lima", "at": "2026-12-27T15:00:00-03:00"}
    document = {"schema_version": "1.0.0", "last": 7, "photos": {"foto-b": decided}}
    jsonschema.validate(document, _json(CONTRACT / "lot-review.schema.json"))
    review = _write(tmp_path / "revisao.json", document)
    said, code = _output(whole, "--review", str(review))
    assert code == 0 and said["packages"][0]["status"] == "made", said
    assert (folder / "recusadas/foto-b_georref_epsg_4674.tif").read_bytes() == image
    assert not list((folder / "georreferenciadas").glob("foto-b*"))
    assert _json(folder / "revisao.json") == document
    told = _json(folder / "fotos.json")
    jsonschema.validate(told, _json(CONTRACT / "lot-photos.schema.json"))
    assert told["summary"] == {"photos": 4, "georeferenced": 1, "not_georeferenced": 3,
                               "refused": 1}  # fmt: skip
    row = next(p for p in told["photos"] if p["name"] == "foto-b")
    assert row["reason"]["code"] == "refused" and Path(row["refused"]["path"]).is_file()
    alone = _json(folder / "sem-georreferencia/foto-b.json")
    jsonschema.validate(alone, _json(CONTRACT / "lot-photo-undelivered.schema.json"))
    jsonschema.validate(_json(folder / "pacote.json"), _json(CONTRACT / "lot-package.schema.json"))
    table = (folder / "fotos.csv").read_text(encoding="utf-8-sig")
    assert "Recusada por Ana Lima em 27/12/2026" in table
    assert "foto-b: Recusada por Ana Lima" in (folder / "LEIA-ME.txt").read_text("utf-8-sig")
    assert {p: p.read_bytes() for p in final.rglob("*") if p.is_file()} == before
    # a change of mind brings it back, and the same review is not made twice
    decided["decision"], document["last"] = "approved", 8
    _write(review, document)
    assert _output(whole, "--review", str(review))[0]["packages"][0]["status"] == "made"
    assert (folder / "georreferenciadas/foto-b_georref_epsg_4674.tif").read_bytes() == image
    assert not (folder / "recusadas").exists()
    assert _output(whole, "--review", str(review))[0]["packages"][0]["status"] == "unchanged"


def test_only_what_the_verifier_left_for_a_person_can_have_a_decision(
    whole: dict[str, Path], tmp_path: Path
) -> None:
    decided = {"decision": "refused", "by": "Ana", "at": "2026-12-27T15:00:00-03:00"}
    document = {"schema_version": "1.0.0", "last": 1, "photos": {"foto-a": decided}}
    said, code = _output(whole, "--review", str(_write(tmp_path / "revisao.json", document)))
    assert code != 0 and "não deixou para revisão: foto-a" in said["problems"][0]
    assert not (whole["out"] / "entrega").exists()
