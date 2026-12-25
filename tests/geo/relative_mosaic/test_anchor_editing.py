"""Points a person places on the photos: told before they are worth anything, kept in another
anchor set, and solved only where they matter (EPIC-100 Lote 2, ADR-076 D7, REQ-ANC-008)."""

import io
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.relative_mosaic.adapters import anchoring_command, editing_command
from dsgeorref_geo.contexts.relative_mosaic.adapters.anchoring_command import adjust_file
from dsgeorref_geo.contexts.relative_mosaic.adapters.anchors_command import anchors_file
from dsgeorref_geo.contexts.relative_mosaic.adapters.building import sha256_of
from dsgeorref_geo.contexts.relative_mosaic.adapters.editing_command import anchor_edit_file, slip
from pyproj import CRS
from test_anchoring import _delivery, _mosaic, _truth

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts/contexts/relative_mosaic/geo/mosaico-relativo"
PROFILE = ROOT / "infra/mosaic-profiles/ancoragem-0.2.0.json"
FAR = 60_000.0  # metres from one component to the other


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _valid(path: Path, name: str) -> Any:
    document = _json(path)
    jsonschema.validate(document, _json(CONTRACT / f"{name}.schema.json"))
    return document


def _two(folder: Path) -> Path:
    """Two strips that no overlap ties: f00..f05, and g00..g05 alike; and `solta`, alone."""
    mosaic = _mosaic(folder / "m")
    file = mosaic / "mosaico-relativo.json"
    document = _json(file)

    def other(name: str) -> str:
        return name.replace("f", "g") if name != "solta" else name

    more = [p | {"name": other(p["name"])} for p in document["photos"] if p["name"] != "solta"]
    document["photos"] += more
    document["pairs"] += [p | {"a": other(p["a"]), "b": other(p["b"])} for p in document["pairs"]]
    first = document["mosaics"][0]
    second = {"id": "componente-2", "photos": [other(n) for n in first["photos"]]}
    document["mosaics"].append(first | second)
    file.write_text(json.dumps(document), encoding="utf-8")
    return mosaic


def _marks(
    folder: Path, name: str, east: float = 0.0, wrong: tuple[int, float] | None = None
) -> Path:
    """What QGIS saves: four points, one of them disabled in the middle; `wrong` is one of the
    four, by its order, and how far to the east it was put by mistake."""
    folder.mkdir(parents=True, exist_ok=True)
    lines = [f"#CRS: {CRS.from_epsg(31981).to_wkt()}"]
    lines.append("mapX,mapY,sourceX,sourceY,enable,dX,dY,residual")
    at = [(300.0, 300.0), (1100.0, 280.0), (1120.0, 1100.0), (290.0, 1130.0)]
    for k, (x, y) in enumerate(at):
        e, n = _truth(name.replace("g", "f") if name != "solta" else "f03", x, y)
        e += east + (wrong[1] if wrong and wrong[0] == k else 0.0)
        lines.append(f"{e},{n},{2 * x},{-2 * y},1,0,0,0")
        if k == 1:
            lines.append("1,1,9,-9,0,0,0,0")
    path = folder / f"{name}.tif.points"  # the name QGIS gives it
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _start(folder: Path, verdicts: dict[str, str]) -> tuple[Path, dict[str, Any]]:
    mosaic = _two(folder)
    previous, adjusted = folder / "ancoras-1.json", folder / "ajuste-1.json"
    options: dict[str, Any] = {"profile": PROFILE, "out": previous}
    if verdicts:
        options["delivery"] = [_delivery(folder / "entrega", verdicts)]
    anchors_file(mosaic, options)
    adjust_file(mosaic, {"anchors": previous, "profile": PROFILE, "out": adjusted})
    return mosaic, {"previous": previous, "adjusted": adjusted, "profile": PROFILE}


def test_immutable_anchorset_impact_preview_scoped_reoptimization_and_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mosaic, given = _start(tmp_path, {"f00": "accepted", "f03": "accepted"})
    before = {p: p.read_bytes() for p in (given["previous"], given["adjusted"])}
    marked = tmp_path / "marcados"
    _marks(marked, "g01", east=FAR)
    _marks(marked, "g04", east=FAR)

    # the preview says what would change, and changes nothing
    solved: list[str] = []
    real = anchoring_command.ground
    monkeypatch.setattr(
        anchoring_command, "ground", lambda part, g: solved.append(part[0]) or real(part, g)
    )
    preview = tmp_path / "previa.json"
    given |= {"points": marked}
    report, code = anchor_edit_file(mosaic, given | {"preview": preview})
    told = _valid(preview, "anchor-impact")
    assert code == 0 and report["verdict"] == told["verdict"] == "helps"
    assert told["affected"] == ["componente-2"] and told["untouched"] == ["componente-1"]
    assert solved == ["g00"]  # the other component is not solved again
    assert told["missing"]["before"]["placed"] == 0 and told["missing"]["after"]["placed"] == 6
    assert [(e["photo"], e["action"], e["points"], e["slip"]) for e in told["edits"]] == [
        ("g01", "placed", 4, None),
        ("g04", "placed", 4, None),
    ]
    assert all(p["before_m"] is None and p["moved_m"] is None for p in told["photos"])
    assert not (tmp_path / "ancoras-2.json").exists()

    # accepting makes another set, that says the one it replaces, and another adjustment
    after = {"out": tmp_path / "ancoras-2.json", "adjusted_out": tmp_path / "ajuste-2.json"}
    report, code = anchor_edit_file(mosaic, given | {"accept": preview} | after)
    assert code == 0 and report["ok"]
    anchors, adjusted = (
        _valid(after["out"], "anchor-set"),
        _valid(after["adjusted_out"], "anchored-mosaic"),
    )
    assert anchors["previous"] == {"sha256": sha256_of(given["previous"])}
    assert adjusted["anchors"] == {"sha256": sha256_of(after["out"])}
    kinds = {p["photo"]: p["kinds"] for p in anchors["photos"]}
    assert kinds == {n: ["accepted"] for n in ("f00", "f03")} | {
        n: ["operator"] for n in ("g01", "g04")
    }
    old = _json(given["adjusted"])
    assert adjusted["components"][0] == old["components"][0]  # as it was, to the last figure
    same = {p["name"]: p for p in old["photos"]}
    assert same and all(same[p["name"]] == p for p in adjusted["photos"] if p["name"] in same)
    # and it is what adjusting everything again would give
    whole = tmp_path / "inteiro.json"
    adjust_file(mosaic, {"anchors": after["out"], "profile": PROFILE, "out": whole})
    assert _json(whole) == adjusted
    # a marked photo still has no file: it is looked for like the others, now with a place
    assert {"g00", "g01"} <= {s["name"] for s in adjusted["suggestions"]}

    # nothing of before was touched, and nothing is ever written over
    assert {p: p.read_bytes() for p in before} == before
    assert anchor_edit_file(mosaic, given | {"accept": preview} | after)[1] == 1
    assert anchor_edit_file(mosaic, given | {"preview": preview})[1] == 1

    # the next edit starts from this one; a photo may be taken out as well
    given = {"previous": after["out"], "adjusted": after["adjusted_out"], "profile": PROFILE}
    third = tmp_path / "previa-3.json"
    report, code = anchor_edit_file(mosaic, given | {"remove": ["g04"], "preview": third})
    assert code == 3 and report["verdict"] == "no_change"  # one is enough to place, less sure
    (row,) = report["edits"]
    assert row["action"] == "removed"


def test_an_edit_that_contradicts_or_changed_since_the_preview_is_refused(tmp_path: Path) -> None:
    verdicts = {"f00": "accepted", "f03": "accepted", "f05": "accepted"}
    mosaic, given = _start(tmp_path, verdicts)
    out = {"out": tmp_path / "a2.json", "adjusted_out": tmp_path / "j2.json"}

    # placed on another crossroads, 3 km away: the ones that were there do not agree
    marked = tmp_path / "longe"
    _marks(marked, "f02", east=3000.0)
    preview = tmp_path / "p1.json"
    report, code = anchor_edit_file(mosaic, given | {"points": marked, "preview": preview})
    assert code == 3 and report["verdict"] == "contradicts"
    assert [(c["type"], c["photos"]) for c in report["new_conflicts"]] == [("outlier", ["f02"])]
    report, code = anchor_edit_file(mosaic, given | {"points": marked, "accept": preview} | out)
    assert code == 3 and "se contradizem" in report["refused"] and not out["out"].exists()

    # one point of the four misplaced: it is named by its number in QGIS, which counts every row
    marked = tmp_path / "trocado"
    _marks(marked, "f02", wrong=(2, 1500.0))
    preview = tmp_path / "p2.json"
    report, code = anchor_edit_file(mosaic, given | {"points": marked, "preview": preview})
    assert code == 3 and report["edits"][0]["slip"]["point"] == 3
    assert report["edits"][0]["slip"]["off_m"] > 500

    # corrected; but the file changed again after the preview, so the preview is not of it
    _marks(marked, "f02")
    preview = tmp_path / "p3.json"
    report, _ = anchor_edit_file(mosaic, given | {"points": marked, "preview": preview})
    assert report["verdict"] in ("helps", "no_change") and not report["new_conflicts"]
    _marks(marked, "f02", east=20.0)
    report, code = anchor_edit_file(mosaic, given | {"points": marked, "accept": preview} | out)
    assert code == 3 and "não é mais esta" in report["refused"] and not out["out"].exists()


def test_a_photo_that_overlaps_no_other_is_placed_by_its_own_points(tmp_path: Path) -> None:
    mosaic, given = _start(tmp_path, {})  # nothing delivered: the zone comes from the points
    _marks(tmp_path / "marcados", "solta")
    options = given | {"points": tmp_path / "marcados", "preview": tmp_path / "p.json"}
    report, code = anchor_edit_file(mosaic, options)
    assert code == 0 and report["affected"] == ["sozinha-solta"]
    assert report["missing"]["after"]["placed"] == 1
    options |= {"preview": None, "accept": tmp_path / "p.json"}
    options |= {"out": tmp_path / "a2.json", "adjusted_out": tmp_path / "j2.json"}
    assert anchor_edit_file(mosaic, options)[1] == 0
    adjusted = _valid(tmp_path / "j2.json", "anchored-mosaic")
    assert adjusted["crs"] == "EPSG:31981"
    assert [s["name"] for s in adjusted["suggestions"]] == ["solta"]


def test_what_cannot_be_used_is_said_and_nothing_is_written(tmp_path: Path) -> None:
    mosaic, given = _start(tmp_path, {"f00": "accepted", "f03": "accepted"})
    good = tmp_path / "bons"
    _marks(good, "f02")
    stranger, empty, twice, one = (tmp_path / n for n in ("outra", "vazia", "duas", "um"))
    _marks(stranger, "f02").rename(stranger / "foto-de-outro-lote.points")
    empty.mkdir()
    _marks(twice, "f02")
    (twice / "f02.points").write_bytes((twice / "f02.tif.points").read_bytes())
    path = _marks(one, "f02")
    path.write_text("\n".join(path.read_text(encoding="utf-8").splitlines()[:3]), encoding="utf-8")
    preview = tmp_path / "p.json"
    other = tmp_path / "outro-ajuste.json"
    other.write_text(
        json.dumps(_json(given["adjusted"]) | {"anchors": {"sha256": "b" * 64}}), encoding="utf-8"
    )
    for change, word in (
        ({"points": stranger}, "foto-de-outro-lote"),
        ({"points": empty}, "nenhum .points"),
        ({"points": twice}, "dois arquivos"),
        ({"points": one}, "pelo menos dois"),
        ({"remove": ["f01"]}, "só tira a foto que tem âncora"),
        ({}, "algo a editar"),
        ({"points": good, "adjusted": other}, "--adjusted não é"),
        ({"points": good, "accept": preview}, "um dos dois"),
    ):
        report, code = anchor_edit_file(mosaic, given | {"preview": preview} | change)
        assert code == 1 and word in report["problems"][0], word
        assert not preview.exists()
    options = given | {"points": good, "accept": given["previous"]}
    assert "--out" in anchor_edit_file(mosaic, options)[0]["problems"][0]


def test_the_command_line_previews(tmp_path: Path) -> None:
    mosaic, given = _start(tmp_path, {"f00": "accepted"})
    _marks(tmp_path / "marcados", "f05")
    args = ["ops", "relative-mosaic-anchor-edit", str(mosaic), "--profile", str(PROFILE)]
    args += ["--previous", str(given["previous"]), "--adjusted", str(given["adjusted"])]
    args += ["--points", str(tmp_path / "marcados"), "--preview", str(tmp_path / "p.json")]
    out = io.StringIO()
    assert cli.main(args, env={}, out=out) == 0
    assert json.loads(out.getvalue())["verdict"] == "helps"


def test_a_slip_is_named_only_when_the_others_agree() -> None:
    square = [(0, (0.0, 0.0)), (1, (4000.0, 0.0)), (2, (4000.0, 4000.0)), (3, (0.0, 4000.0))]
    good = [(k, p, (p[0] * 2.5, -p[1] * 2.5)) for k, p in square]
    assert slip(good) is None and slip(good[:3]) is None
    moved = [*good[:2], (2, good[2][1], (good[2][2][0] + 2000.0, good[2][2][1])), good[3]]
    found = slip(moved)
    assert found is not None and found["point"] == 2 and found["off_m"] == pytest.approx(2000, 0.01)
    # the relief moves points by a hundred metres or so, and that is no mistake
    relief = [(k, p, (g[0] + 100.0 * (k % 2), g[1])) for k, p, g in good]
    assert slip(relief) is None
    assert editing_command.SLIP_M == 500.0


def test_the_hand_of_a_person_is_not_taken_for_a_mistake() -> None:
    old = _json(ROOT / "infra/mosaic-profiles/ancoragem-0.1.0.json")
    new = _json(PROFILE)
    jsonschema.validate(new, _json(CONTRACT / "anchoring-profile.schema.json"))
    changed = {k for k in new if new[k] != old[k]} - {"profile_id", "note"}
    assert changed == {"sigma_operator_m"}
    measured = _json(ROOT / "infra/benchmarks/mosaics/benchmark-epic-100-marcacao.json")
    refused = {(r["sigma_operator_m"], r["noise_m"]): r["good_refused"] for r in measured["hand"]}
    sigma = new["sigma_operator_m"]
    assert refused[sigma, 100] == 0 < refused[old["sigma_operator_m"], 100]
    assert all(r["named"] >= 0.8 * r["trials"] for r in measured["wrong_photo"])


def test_the_lot_script_shows_first_and_only_then_does() -> None:
    folder = ROOT / "infra/lots"
    script = (folder / "lote-marcar.ps1").read_text(encoding="utf-8")
    shown, done = script.index('"--preview"'), script.index('"--accept"')
    leaves = script.index("\n    return\n}")
    assert script.index("if (-not $Valer) {") < shown < leaves < done
    assert done < script.index('lote-completar.ps1" -Cascata $Cascata -Raiz')
    assert script.index("a entrega mudou depois da prévia") < done
    whole = (folder / "lote-completar.ps1").read_text(encoding="utf-8")
    assert whole.count("+ (Marcados))") == 2  # what a person placed goes on being worth
    assert "ancoragem-0.2.0.json" in script and "ancoragem-0.2.0.json" in whole
