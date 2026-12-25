"""The anchors of a relative mosaic and its joint adjustment to the ground (EPIC-099, ADR-076,
REQ-ANC-001, REQ-ANC-002, REQ-ANC-004)."""

import io
import json
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.relative_mosaic.adapters.anchoring_command import adjust_file
from dsgeorref_geo.contexts.relative_mosaic.adapters.anchors_command import anchors_file, photo_of
from dsgeorref_geo.contexts.relative_mosaic.adapters.grounding import ground
from dsgeorref_geo.contexts.relative_mosaic.domain.anchoring import (
    parse_anchoring_profile,
    state,
    suggestions,
)
from dsgeorref_geo.contexts.relative_mosaic.domain.anchors import Anchor, parse_set, spread
from dsgeorref_geo.contexts.relative_mosaic.domain.graph import Edge
from dsgeorref_geo.contexts.relative_mosaic.domain.profile import MosaicError
from pyproj import CRS
from test_mosaic_verifier import SIDE, STEP, block

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts/contexts/relative_mosaic/geo/mosaico-relativo"
PROFILE = ROOT / "infra/mosaic-profiles/ancoragem-0.1.0.json"
GSD = 10.0
WEST, NORTH = 700_000.0, 7_700_000.0
SHA = "a" * 64


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _valid(document: Any, name: str) -> None:
    jsonschema.validate(document, _json(CONTRACT / f"{name}.schema.json"))


def _truth(name: str, x: float, y: float) -> tuple[float, float]:
    """Where a pixel of photo `f<row><column>` falls."""
    row, column = int(name[1]), int(name[2:])
    return WEST + GSD * (column * STEP + x), NORTH - GSD * (row * STEP + y)


def _anchors(name: str, kind: str = "accepted", east: float = 0.0) -> list[Anchor]:
    at = [(x, y) for x in (200.0, 700.0, 1200.0) for y in (200.0, 700.0, 1200.0)]
    places = [(p, _truth(name, *p)) for p in at]
    sigma = 30.0 if kind == "accepted" else 60.0
    return [Anchor(name, kind, p, (e + east, n), sigma, SHA) for p, (e, n) in places]


def _solve(names: list[str], edges: list[Edge], anchors: dict[str, list[Anchor]]) -> list[Any]:
    profile = parse_anchoring_profile(_json(PROFILE))
    return ground(names, (edges, anchors, dict.fromkeys(names, (SIDE, SIDE)), 1, profile))


def _off(part: Any, name: str) -> float:
    x, y, w = part.to_ground[name] @ [SIDE / 2, SIDE / 2, 1.0]
    east, north = _truth(name, SIDE / 2, SIDE / 2)
    return float(np.hypot(x / w - east, y / w - north))


def test_joint_anchored_per_image_homography_optimization_and_component_split() -> None:
    names, edges = block(2, 8, noise=2.0)
    anchors = {n: _anchors(n) for n in ("f00", "f16", "f03")}
    (part,) = _solve(names, edges, anchors)
    assert part.anchored == ["f00", "f03", "f16"] and not part.quarantined
    assert max(_off(part, n) for n in names) < 100  # 2 px of noise per overlap, 20 m
    # a homography of its own per photo, and more doubt the farther from an anchor
    assert len({part.to_ground[n].tobytes() for n in names}) == len(names)
    alone = _solve(names, edges, {n: _anchors(n) for n in ("f00", "f10")})[0]
    assert alone.uncertainty_m["f07"] > 3 * alone.uncertainty_m["f01"]

    # one false anchor leaves, whoever it is beside, and the rest stays right
    for wrong in ("f07", "f03"):
        held = {n: _anchors(n) for n in ("f00", "f03", "f12", "f16", "f07")}
        held[wrong] = _anchors(wrong, east=3000.0)
        (part,) = _solve(names, edges, held)
        assert [q["photo"] for q in part.quarantined] == [wrong]
        assert wrong not in part.anchored and max(_off(part, n) for n in names) < 100

    # two photos that contradict each other: nobody knows which is right
    (part,) = _solve(names, edges, {"f00": _anchors("f00"), "f07": _anchors("f07", east=5000.0)})
    assert not part.to_ground and len(part.quarantined) == 2

    # a wrong overlap in the middle of a strip: both sides agree with themselves, so it is cut
    names, edges = block(1, 8)
    edges = [e for e in edges if (e.a, e.b) != ("f03", "f04")]
    bad = np.array([[1.0, 0.0, -STEP + 400.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
    edges.append(Edge("f03", "f04", 300, bad))
    anchors = {n: _anchors(n) for n in ("f00", "f02", "f03", "f04", "f05", "f07")}
    parts = _solve(names, edges, anchors)
    assert sorted(p.photos for p in parts) == [names[:4], names[4:]]
    assert all(_off(p, n) < 5 for p in parts for n in p.photos)


def _mosaic(folder: Path, rows: int = 1, cols: int = 6) -> Path:
    names, edges = block(rows, cols)
    photos = [
        {
            "name": n,
            "file": f"{n}.tif",
            "path": f"/x/{n}.tif",
            "sha256": SHA,
            "width": int(SIDE) * 2,
            "height": int(SIDE) * 2,
        }
        for n in [*names, "solta"]
    ]
    up = np.diag([2.0, 2.0, 1.0])
    pairs = [
        {
            "a": e.a,
            "b": e.b,
            "inliers": e.inliers,
            "homography": (up @ e.homography @ np.linalg.inv(up)).tolist(),
        }
        for e in edges
    ]
    document = {
        "schema_version": "1.2.0",
        "work_scale": 2,
        "photos": photos,
        "pairs": pairs,
        "weak_bridges_dropped": [],
        "mosaics": [{"id": "componente-1", "photos": names, "dropped_overlaps": []}],
    }
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "mosaico-relativo.json").write_text(json.dumps(document), encoding="utf-8")
    return folder


def _points(path: Path, name: str, epsg: int = 31981, extra: int = 0) -> Path:
    """A QGIS file: nine good points at full resolution, many in one corner, one disabled."""
    at = [(x, y) for x in (200.0, 700.0, 1200.0) for y in (200.0, 700.0, 1200.0)]
    at += [(100.0 + k, 100.0 + k) for k in range(extra)]
    lines = [
        f"#CRS: {CRS.from_epsg(epsg).to_wkt()}",
        "mapX,mapY,sourceX,sourceY,enable,dX,dY,residual",
    ]
    for x, y in at:
        east, north = _truth(name, x, y)
        north -= 10_000_000 if epsg == 32621 else 0  # as the USGS writes the south
        lines.append(f"{east},{north},{2 * x},{-2 * y},1,0,0,0")
    lines.append("0,0,10,-10,0,0,0,0")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _delivery(folder: Path, verdicts: dict[str, str]) -> Path:
    for k, (name, verdict) in enumerate(verdicts.items()):
        folder.mkdir(parents=True, exist_ok=True)
        text = json.dumps({"verdict": verdict})
        (folder / f"{name}_georref.sgv-verdict.json").write_text(text, encoding="utf-8")
        epsg = 32621 if k % 2 else 31981  # Landsat and CBERS references in one lot
        _points(folder / "pontos" / f"{name}-operacional-landsat-tm-v1.points", name, epsg, 40)
    return folder


def test_distributed_external_anchor_sources_provenance_uncertainty_and_coverage(
    tmp_path: Path,
) -> None:
    mosaic = _mosaic(tmp_path / "m")
    verdicts = {"f00": "accepted", "f01": "reviewable", "f02": "rejected", "f03": "accepted"}
    delivery = _delivery(tmp_path / "entrega", verdicts)
    check = tmp_path / "vizinhas.json"
    rows = [{"photo_id": "f03", "status": "disagrees"}, {"photo_id": "f00", "status": "agrees"}]
    check.write_text(json.dumps({"photos": rows}), encoding="utf-8")
    hand = _points(tmp_path / "mao.points", "f04")
    out = tmp_path / "ancoras.json"
    args = [
        "ops",
        "relative-mosaic-anchors",
        str(mosaic),
        "--delivery",
        str(delivery),
        "--check",
        str(check),
        "--operator",
        f"f04={hand}",
        "--profile",
        str(PROFILE),
        "--out",
        str(out),
    ]
    report = io.StringIO()
    assert cli.main(args, env={}, out=report) == 0
    document = _json(out)
    _valid(document, "anchor-set")
    # rejected, or in disagreement with its neighbours: no anchor, and still to be solved
    assert {a["photo"] for a in document["anchors"]} == {"f00", "f01", "f04"}
    assert document["unsettled"] == ["f02", "f03", "f04", "f05", "solta"]
    assert document["crs"] == "EPSG:31981"
    kinds = {p["photo"]: p["kinds"] for p in document["photos"]}
    assert kinds == {"f00": ["accepted"], "f01": ["reviewable"], "f04": ["operator"]}
    sigma = {a["kind"]: a["sigma_m"] for a in document["anchors"]}
    assert sigma["reviewable"] > sigma["accepted"]  # a reviewable one weighs less
    # forty points in a corner say no more than one, and every anchor says its source
    assert all(p["anchors"] <= 10 and p["coverage"] > 0.5 for p in document["photos"])
    assert {a["source_sha256"] for a in document["anchors"]} == {
        s["sha256"] for s in document["sources"]
    }
    for a in document["anchors"]:  # both references land on the same ground
        x, y = (v / 2 for v in a["pixel"])
        assert np.hypot(*np.subtract(a["ground"], _truth(a["photo"], x, y))) < 0.01

    # another choice is another set, which says the one it replaces
    options = {"profile": PROFILE, "out": out, "delivery": [delivery]}
    report_, code = anchors_file(mosaic, options)
    assert code == 1 and "não é alterado" in report_["problems"][0]
    again = tmp_path / "ancoras-2.json"
    assert anchors_file(mosaic, options | {"out": again, "previous": out})[1] == 0
    assert _json(again)["previous"] is not None and _json(again)["photos"][-1]["photo"] == "f03"
    # a stored set that was touched is refused
    sizes = {p["name"]: (2800, 2800) for p in _json(mosaic / "mosaico-relativo.json")["photos"]}
    assert len(parse_set(document, sizes)) == len(document["anchors"])
    document["anchors"][0]["ground"][0] += 1
    with pytest.raises(MosaicError, match="alterado"):
        parse_set(document, sizes)


def test_partial_anchor_states_subcomponents_and_immutable_artifacts(tmp_path: Path) -> None:
    mosaic = _mosaic(tmp_path / "m")

    def adjusted(name: str, verdicts: dict[str, str]) -> tuple[Any, dict[str, Any], int]:
        anchors, out = tmp_path / f"{name}.json", tmp_path / f"{name}-ajuste.json"
        delivery = _delivery(tmp_path / name, verdicts)
        anchors_file(mosaic, {"profile": PROFILE, "out": anchors, "delivery": [delivery]})
        report, code = adjust_file(mosaic, {"anchors": anchors, "profile": PROFILE, "out": out})
        _valid(_json(out), "anchored-mosaic")
        return _json(out), report, code

    document, report, code = adjusted("duas", {"f00": "accepted", "f04": "accepted"})
    assert code == 3 and report["components"] == {"componente-1": "anchored"}
    # only the photos without an answer get a suggestion: a settled one is never touched
    assert [s["name"] for s in document["suggestions"]] == ["f01", "f02", "f03", "f05"]
    assert document["without_suggestion"] == [{"name": "solta", "reason": "no_anchor"}]
    assert document["role"] == "bootstrap" and len(document["photos"]) == 6
    assert all(abs(s["turn_deg"]) < 2 for s in document["suggestions"])  # flown north up
    before = (tmp_path / "duas-ajuste.json").read_bytes()
    again = {"anchors": tmp_path / "duas.json", "profile": PROFILE}
    assert adjust_file(mosaic, again | {"out": tmp_path / "duas-ajuste.json"})[1] == 1
    assert (tmp_path / "duas-ajuste.json").read_bytes() == before  # never overwritten

    assert adjusted("uma", {"f02": "accepted"})[0]["components"][0]["state"] == "partial"
    nothing, _, code = adjusted("nenhuma", {"f02": "rejected"})
    assert code == 3 and nothing["components"][0]["state"] == "unanchored"
    assert not nothing["suggestions"] and not nothing["photos"]
    # the anchors of another mosaic are refused
    other = _mosaic(tmp_path / "outro", cols=5)
    report, code = adjust_file(other, again | {"out": tmp_path / "x.json"})
    assert code == 1 and "outro mosaico" in report["problems"][0]


def test_what_is_only_read_on_a_photo_never_anchors() -> None:
    names, edges = block(1, 4)
    read = Anchor("f01", "reading", (700.0, 700.0), _truth("f01", 700, 700), 500.0, SHA)
    (part,) = _solve(names, edges, {"f01": [read]})
    assert not part.to_ground
    # nor does one point alone, whoever placed it: it does not say how the mosaic lies
    (part,) = _solve(names, edges, {"f00": _anchors("f00")[:1], "f01": [read]})
    assert not part.to_ground
    # against a photo that holds, it is the reading that leaves
    far = Anchor("f01", "reading", (700.0, 700.0), (WEST + 90_000.0, NORTH), 100.0, SHA)
    held = {n: _anchors(n) for n in ("f00", "f03")}
    (part,) = _solve(names, edges, held | {"f01": [far]})
    assert [q["photo"] for q in part.quarantined] == ["f01"]
    (part,) = _solve(names, edges, {"f01": [read], "f03": _anchors("f03")})
    assert part.anchored == ["f01", "f03"] and max(_off(part, n) for n in names) < 100
    assert [state(*n) for n in ((2, 0, 2), (1, 0, 2), (0, 3, 2), (0, 0, 2))] == [
        "anchored",
        "partial",
        "partial",
        "unanchored",
    ]
    found, left = suggestions(["a", "b"], {"a": {"uncertainty_m": 5000.0}}, 2000.0)
    assert not found and [r["reason"] for r in left] == ["too_uncertain", "no_anchor"]


def test_the_profile_the_points_and_the_names_are_checked() -> None:
    profile = _json(PROFILE)
    _valid(profile, "anchoring-profile")
    for change in ({"cells": 4.5}, {"max_sigmas": 0}, {"schema_version": "2.0.0"}, {"other": 1}):
        with pytest.raises(MosaicError):
            parse_anchoring_profile(profile | change)
    with pytest.raises(MosaicError, match="fora da foto"):
        spread([((-1.0, 5.0), (0.0, 0.0))], (100, 100), 4)
    photos = {"img-1": "img_1", "img-10": "img_10"}
    assert photo_of("img-10-operacional-landsat-tm-v1", photos) == "img_10"
    assert photo_of("img_1_georref", photos) == "img_1" and photo_of("img-2", photos) is None


def test_the_adjustment_runs_in_every_lot_unless_turned_off_and_never_stops_one() -> None:
    texts = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "infra/lots").glob("*.ps1")}
    for name, text in texts.items():
        calls = [
            c
            for c in ("relative-mosaic-anchors", "relative-mosaic-adjust", "lot-look-again")
            if f'Ops "{c}"' in text
        ]
        if name == "lote-marcar.ps1":  # only to say what the points would change
            assert "lot-look-again" not in calls
            continue
        assert not calls or name == "lote-completar.ps1", name
        assert "[switch]$Ajuste" not in text, name
    for name in ("lote-completo.ps1", "lote-entrega.ps1", "lote-cascata.ps1"):
        assert "[switch]$SemAjuste" in texts[name], name
        assert "-SemAjuste:$SemAjuste" in texts[name], name  # passed on as it came
    script = texts["lote-completar.ps1"]
    # only one place starts it, under the switch, and before the photos beside are the reference
    assert script.count("Procurar $K") == 1
    opened = script.index("if ((Ultima) -and $Ajuste) {")
    assert opened < script.index("Procurar $K") < script.index('Ops "lot-neighbours"')
    # without a mosaic it is skipped, and a failure in it is told and goes on to the neighbours
    assert "$Ajuste = -not $SemAjuste" in script and "$Ajuste = $false" in script
    caught = script.index("} catch {", opened)
    assert script.index("Procurar $K") < caught < script.index('Ops "lot-neighbours"')
    # what it finds goes through the same door as any other photo
    assert script.count("= Entrar ") == 3 and script.count('Ops "neighbour-confirm"') == 1


def test_the_benchmark_shows_the_gain_over_the_search() -> None:
    measured = _json(ROOT / "infra/benchmarks/mosaics/benchmark-epic-099-ancoragem.json")
    hidden, today = measured["one_hidden"], measured["search_today"]
    assert hidden["photos"] == today["photos"] == 103
    assert hidden["error_max_m"] < today["error_median_m"] / 4
    assert all(r["good_set_aside"] == 0 for r in measured["false_anchor"])
