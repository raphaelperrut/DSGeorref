"""EPIC-112 Lote 2 (ADR-074 D3, D4): the national triage with the AI matchers.

The world is the one of test_reference_triage.py. The matchers are stand-ins (SIFT, one that
finds nothing, one that fails): what is checked is the order, what each step passes on, the
margin, the budget, the cache and the outputs. The real packs run in the benchmark."""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import jsonschema
import numpy as np
import pytest
from dsgeorref_geo.contexts.reference_discovery.adapters.triage_images import pieces, sheet_image
from dsgeorref_geo.contexts.reference_discovery.adapters.triage_matchers import (
    FAILURES,
    _failed,
    matcher_triage_file,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.triage_queries import Given
from dsgeorref_geo.contexts.reference_discovery.domain.triage import TriageError
from dsgeorref_geo.contexts.reference_discovery.domain.triage.matchers import (
    parse_matcher_profile,
    together,
)
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from test_reference_triage import WEST, _options, world

__all__ = ["world"]
ROOT = Path(__file__).resolve().parents[4]
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/triagem-nacional"
OFFICIAL = ROOT / "infra/triage-profiles/triagem-nacional-0.2.0.json"
PACK = {"pack_id": "p", "pack_version": "1.0.0", "pack_sha256": "a" * 64}


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class Sift:
    def __init__(self) -> None:
        self.calls = 0

    def match(self, target: Any, target_mask: Any, reference: Any, reference_mask: Any) -> Any:
        self.calls += 1
        sift = cv2.SIFT.create(nfeatures=3000)
        p, d = sift.detectAndCompute(target, target_mask)
        q, e = sift.detectAndCompute(reference, reference_mask)
        found = cv2.BFMatcher(cv2.NORM_L2).knnMatch(d, e, k=2)
        good = [m[0] for m in found if len(m) == 2 and m[0].distance < 0.8 * m[1].distance]
        a = np.array([p[g.queryIdx].pt for g in good], np.float64).reshape(-1, 2)
        b = np.array([q[g.trainIdx].pt for g in good], np.float64).reshape(-1, 2)
        return a, b, len(p), len(q)


class Describes(Sift):
    """A matcher that also analyses one image alone, as LoFTR does (EPIC-112 Lote 3)."""

    def __init__(self) -> None:
        super().__init__()
        self.described = 0

    def describe(self, image: Any, mask: Any) -> Any:
        self.described += 1
        points, found = cv2.SIFT.create(nfeatures=3000).detectAndCompute(image, mask)
        where = np.array([p.pt for p in points], np.float64).reshape(-1, 2)
        return {"points": where, "found": np.zeros((0, 128)) if found is None else found}

    def match_described(self, target: Any, reference: Any) -> Any:
        d, e = (np.asarray(x["found"], "float32") for x in (target, reference))
        if min(len(d), len(e)) < 2:
            return np.zeros((0, 2)), np.zeros((0, 2))
        found = cv2.BFMatcher(cv2.NORM_L2).knnMatch(d, e, k=2)
        good = [m[0] for m in found if len(m) == 2 and m[0].distance < 0.8 * m[1].distance]
        return (target["points"][[g.queryIdx for g in good]],
                reference["points"][[g.trainIdx for g in good]])  # fmt: skip


class Nothing(Sift):
    def match(self, *_: Any) -> Any:
        self.calls += 1
        return np.zeros((0, 2)), np.zeros((0, 2)), 0, 0


class Fails(Sift):
    def match(self, *_: Any) -> Any:
        self.calls += 1
        raise ValueError("bad allocation")


class NorthOnly(Sift):
    """As the learnt matchers: matches only what is within a few degrees of its place."""

    def match(self, *images: Any) -> Any:
        a, b, n, m = super().match(*images)
        if len(a) >= 8:
            matrix, _ = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC)
            if abs(np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0]))) < 10:
                return a, b, n, m
        return np.zeros((0, 2)), np.zeros((0, 2)), n, m


def _profile(root: Path, name: str, **change: Any) -> Path:
    document = _load(OFFICIAL)
    for step in document["matchers"]:
        step.update(gsd_m=100.0, keep=3)
    path = root / name
    path.write_text(json.dumps({**document, **change}), encoding="utf-8")
    return path


def _run(world: dict[str, Any], out: str, first: Any, second: Any, **extra: Any) -> Any:
    root = world["root"]
    options = _options(world, out, fine=None, **{"profile": _profile(root, "ia.json"), **extra})
    given = {"loftr": Given(first, PACK), "disk-lightglue": Given(second, PACK)}
    return (*matcher_triage_file(world["mosaic"], options, given), Path(options["out"]))


def test_the_matchers_run_in_order_and_the_true_sheet_comes_first(world: dict[str, Any]) -> None:
    first, second = Sift(), Sift()
    report, code, out = _run(world, "ia", first, second)
    assert code == 0 and report["complete"] and report["candidates"][0]["mi"] == "T5", report
    document = _load(out / "triagem.json")
    jsonschema.validate(document, _load(CONTRACT / "matcher-triage.schema.json"))
    best = document["candidates"][0]
    assert set(best["inliers_by_matcher"]) == {"disk-lightglue", "loftr"}
    assert best["inliers"] == sum(best["inliers_by_matcher"].values())
    assert abs(best["scale"] - 1) < 0.1 and abs(abs(best["rotation_deg"]) - 30) < 3
    lon, lat = best["footprint"][0]  # where the cut started
    assert abs(lon - (WEST + 0.67)) < 0.01 and abs(lat - (-14.5 - 0.69)) < 0.01
    # the second step sees only what the first passed on
    assert first.calls == 9 and second.calls == len(document["matchers"][0]["top"]) - 8
    with sqlite3.connect(out / "triagem.gpkg") as db:
        row = db.execute(
            "SELECT busca_loftr, busca_disk_lightglue, posicao_disk_lightglue "
            "FROM folhas WHERE mi = 'T5'"
        ).fetchone()
        unseen = db.execute(
            "SELECT count(*) FROM folhas WHERE busca_disk_lightglue = 'nao_avaliada'"
        )
        assert row == ("selecionada", "selecionada", 1) and unseen.fetchone() == (8,)
    # again: everything from the cache, the same answer
    again, code, _ = _run(world, "ia", first, second)
    assert code == 0 and first.calls == 9 and again["candidates"] == report["candidates"]


def test_a_known_turn_is_where_the_turns_start(world: dict[str, Any]) -> None:
    """EPIC-101: the mosaic lies 30 degrees off; this matcher only sees it near its place."""
    first = NorthOnly()
    report, code, out = _run(world, "sem-giro", first, Nothing())
    assert code == 3 and report["candidates"] == []
    for turn in (30.0, -30.0):
        report, code, out = _run(world, f"giro{turn}", NorthOnly(), Nothing(), turn=turn)
        if code == 0:
            break
    assert code == 0 and report["candidates"][0]["mi"] == "T5"
    assert abs(_load(out / "triagem.json")["turn_deg"]) == 30.0


def test_a_search_around_another_one_only_sees_the_sheets_near_its_best(
    world: dict[str, Any],
) -> None:
    """EPIC-101: the groups of a lot are searched around the one that led."""
    root = world["root"]
    lead = root / "lider"
    lead.mkdir()
    (lead / "triagem.json").write_text(
        json.dumps({"candidates": [{"mi": "T1"}, {"mi": "T9"}]}), encoding="utf-8"
    )
    first = Sift()
    around = {"near": lead, "near_top": 1, "near_ring": 1, "turn": 0.0}
    report, code, out = _run(world, "perto", first, Sift(), **around)
    document = _load(out / "triagem.json")
    jsonschema.validate(document, _load(CONTRACT / "matcher-triage.schema.json"))
    assert code == 0 and first.calls == document["sheets"] == 4  # a corner of the 3 x 3 grid
    assert document["near"] == str(lead) and report["candidates"][0]["mi"] == "T5"
    for bad in ({"near_ring": 0}, {"near_top": 99}):
        assert _run(world, "ruim", Sift(), Sift(), **{**around, **bad})[1] == 1
    (lead / "triagem.json").write_text(json.dumps({"candidates": []}), encoding="utf-8")
    report, code, _ = _run(world, "vazia", Sift(), Sift(), **around)
    assert code == 1 and "nenhuma folha da grade" in report["problems"][0]
    # the operator names the sheet instead (EPIC-033); the same four are seen
    named: dict[str, Any] = {"around": ["T1"], "near_ring": 1, "turn": 0.0}
    seen = Sift()
    report, code, out = _run(world, "dita", seen, Sift(), **named)
    document = _load(out / "triagem.json")
    jsonschema.validate(document, _load(CONTRACT / "matcher-triage.schema.json"))
    assert code == 0 and seen.calls == 4 and document["near"] == "MI T1"
    assert _run(world, "fora", Sift(), Sift(), **{**named, "around": ["X"]})[1] == 1


class OffTheMiddle(Sift):
    """Sees nothing in the window whose middle is near the mosaic: only one between sheets."""

    def match(self, target: Any, target_mask: Any, reference: Any, reference_mask: Any) -> Any:
        a, b, n, m = super().match(target, target_mask, reference, reference_mask)
        middle = np.array(reference.shape[::-1]) / 2
        if len(b) >= 8 and np.hypot(*(np.median(b, axis=0) - middle)) > 150:  # 15 km
            return a, b, n, m
        return np.zeros((0, 2)), np.zeros((0, 2)), n, m


def test_a_search_around_a_place_also_looks_between_the_sheets(world: dict[str, Any]) -> None:
    """EPIC-101, ADR-075 D18: a strip on the line between two sheets shows cut in both."""
    lead = world["root"] / "lider-entre"
    lead.mkdir()
    (lead / "triagem.json").write_text(json.dumps({"candidates": [{"mi": "T5"}]}))
    around: dict[str, Any] = {"near": lead, "near_top": 1, "near_ring": 1}
    where = []
    kept = {"features": world["root"] / "analise-entre"}
    between = OffTheMiddle()
    for name, matcher, more in (("normal", Sift(), {"turn": 0.0}), ("entre", between, {}),
                                ("descrita", Describes(), kept)):  # fmt: skip
        report, code, out = _run(world, name, matcher, Sift(), **around, **more)
        assert code == 0 and report["candidates"][0]["mi"] == "T5"
        where.append(np.array(_load(out / "triagem.json")["candidates"][0]["footprint"]))
    assert between.calls == 9 + 40  # the sheets and the windows between them, each once
    assert max(np.abs(w - where[0]).max() for w in where) < 0.002
    _, _, out = _run(world, "so-folhas", OffTheMiddle(), Sift(), **around, turn=0.0)
    assert _load(out / "triagem.json")["matchers"][0]["matched"] == 0


@pytest.mark.parametrize("first", [Nothing, Fails])
def test_a_matcher_that_finds_nothing_discards_nothing(world: dict[str, Any], first: Any) -> None:
    second = Sift()
    report, code, out = _run(world, f"nada-{first.__name__}", first(), second)
    assert code == 0 and second.calls == 9 and report["candidates"][0]["mi"] == "T5"
    step = _load(out / "triagem.json")["matchers"][0]
    assert step["matched"] == 0 and step["problems"] == (9 if first is Fails else 0)


def test_the_budget_stops_the_search_and_the_next_run_goes_on(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from dsgeorref_geo.contexts.reference_discovery.adapters import triage_matchers

    clock = iter(range(0, 100_000, 10))
    monkeypatch.setattr(triage_matchers.time, "monotonic", lambda: float(next(clock)))
    short = _profile(world["root"], "curto.json", budget_hours=0.02)  # 72 s
    first = Sift()
    report, code, out = _run(world, "curto", first, Sift(), profile=short)
    assert code == 3 and not report["complete"] and 0 < first.calls < 9 and "next" in report
    jsonschema.validate(_load(out / "triagem.json"), _load(CONTRACT / "matcher-triage.schema.json"))
    monkeypatch.undo()
    # the last line cut by an interruption is matched again
    (stored,) = (out / "cache").glob("loftr-*.jsonl")
    before = first.calls
    stored.write_text(stored.read_text(encoding="utf-8")[:-5], encoding="utf-8")
    report, code, _ = _run(world, "curto", first, Sift(), profile=short)
    assert code == 0 and first.calls == before + (9 - before) + 1
    assert report["candidates"][0]["mi"] == "T5"


def test_the_profile_the_packs_and_the_mosaics_must_agree(world: dict[str, Any]) -> None:
    document = _load(OFFICIAL)
    jsonschema.validate(document, _load(CONTRACT / "matcher-triage-profile.schema.json"))
    assert parse_matcher_profile(document).steps[0].matcher_id == "loftr"
    step = document["matchers"][0]
    for change in (
        {"schema_version": "1.0.0"},
        {"matchers": []},
        {"matchers": [step, step]},
        {"matchers": [{**step, "mosaic": "outro"}]},
        {"matchers": [{**step, "keep": 1.5}]},
        {"matchers": [{**step, "rotations_deg": []}]},
        {"matchers": [{**step, "rotations_deg": [200]}]},
        {"budget_hours": 0},
        {"extra": 1},
    ):
        with pytest.raises(TriageError):
            parse_matcher_profile({**document, **change})
    options = _options(world, "x", profile=_profile(world["root"], "ia.json"))
    only = {"loftr": Given(Sift(), PACK)}
    assert matcher_triage_file(world["mosaic"], options, only)[1] == 1  # a pack is missing
    both = {**only, "disk-lightglue": Given(Sift(), PACK)}
    assert matcher_triage_file(world["mosaic"], {**options, "coarse": "nada.tif"}, both)[1] == 1


def test_a_sheet_both_matchers_point_to_comes_first() -> None:
    a = [{"fid": 1, "mi": "A", "inliers": 20, "scale": 1.0}, {"fid": 2, "mi": "B", "inliers": 15}]
    b = [{"fid": 2, "mi": "B", "inliers": 12}, {"fid": 3, "mi": "C", "inliers": 0}]
    assert [(r["mi"], r["inliers"]) for r in together([a, b])] == [("B", 27), ("A", 20)]


def test_the_second_matcher_sees_the_mosaic_in_the_turn_the_first_one_found(
    world: dict[str, Any],
) -> None:
    """The mosaic is 30 degrees off north: a matcher that needs it aligned finds the sheet
    after another one estimated the turn, or by trying turns itself; else it finds nothing."""
    report, code, out = _run(world, "giro", Sift(), NorthOnly())
    assert code == 0 and report["candidates"][0]["mi"] == "T5"
    best = _load(out / "triagem.json")["candidates"][0]
    assert min(best["inliers_by_matcher"].values()) > 0  # both found it
    assert abs(abs(best["rotation_deg"]) - 30) < 3  # of the original mosaic
    lon, lat = best["footprint"][0]
    assert abs(lon - (WEST + 0.67)) < 0.01 and abs(lat - (-14.5 - 0.69)) < 0.01
    step = {**_load(OFFICIAL)["matchers"][0], "gsd_m": 100.0}
    for turns, found in (([0], []), ([-30, 0, 30], ["T5"])):
        name = f"giros-{len(turns)}"
        change = {"matchers": [{**step, "rotations_deg": turns}]}
        options = _options(world, name, fine=None,
                           profile=_profile(world["root"], f"{name}.json", **change))  # fmt: skip
        only = {"loftr": Given(NorthOnly(), PACK)}
        report, _ = matcher_triage_file(world["mosaic"], options, only)
        assert [c["mi"] for c in report["candidates"]][:1] == found


def test_what_is_kept_of_brazil_serves_the_next_search(world: dict[str, Any]) -> None:
    """EPIC-112 Lote 3: the first search analyses the 9 sheets and keeps them; another lot
    only analyses its own mosaic, and finds the same sheet. A damaged file is made again, and
    another national mosaic never reads what was kept of this one."""
    kept = world["root"] / "analise"
    first = Describes()
    report, code, out = _run(world, "guarda", first, Sift(), features=str(kept))
    assert code == 0 and report["candidates"][0]["mi"] == "T5"
    assert first.described == 10 and first.calls == 0  # 9 sheets and the mosaic
    document = _load(out / "triagem.json")
    jsonschema.validate(document, _load(CONTRACT / "matcher-triage.schema.json"))
    assert [m["described"] for m in document["matchers"]] == [True, False]
    (folder,) = kept.iterdir()
    assert len(list(folder.glob("*.npz"))) == 9 and not list(folder.glob("*.parte"))
    (folder / "3.npz").write_bytes(b"cortado")
    second = Describes()
    again, code, _ = _run(world, "reusa", second, Sift(), features=str(kept))
    assert code == 0 and second.described == 2  # the damaged sheet and the mosaic
    assert again["candidates"] == report["candidates"]
    other = Describes()
    raster = world["root"] / "outro.tif"
    raster.write_bytes(Path(_options(world, "x")["coarse"]).read_bytes())
    _run(world, "outro", other, Sift(), features=str(kept), coarse=str(raster))
    assert other.described == 10 and len(list(kept.iterdir())) == 2


@pytest.mark.parametrize("kind", [Sift, Describes])
def test_a_long_mosaic_goes_in_pieces_at_the_same_pixel(world: dict[str, Any], kind: Any) -> None:
    """The mosaic is 150 x 200 px at 100 m: with images of up to 120 px it goes in pieces, and
    the sheet, the place and the pixel are the same."""
    whole, _, _ = _run(world, f"inteiro-{kind.__name__}", kind(), Sift())
    profile = _profile(world["root"], "pedacos.json", max_side_px=120)
    keep = {"features": str(world["root"] / f"p-{kind.__name__}")}
    report, code, out = _run(
        world, f"pedacos-{kind.__name__}", kind(), Sift(), profile=profile, **keep
    )
    assert code == 0 and report["candidates"][0]["mi"] == "T5" == whole["candidates"][0]["mi"]
    document = _load(out / "triagem.json")
    assert {m["working_gsd_m"] for m in document["matchers"]} == {100.0}
    lon, lat = document["candidates"][0]["footprint"][0]
    assert abs(lon - (WEST + 0.67)) < 0.01 and abs(lat - (-14.5 - 0.69)) < 0.01


def test_the_pieces_cover_the_image_and_overlap() -> None:
    grey = np.full((250, 90), 200, np.uint8)
    mask = np.full_like(grey, 255)
    mask[:100] = 0  # the first piece has no image
    found = pieces((grey, mask), 100)
    assert [start for _, start in found] == [(0, 60), (0, 120), (0, 150)]
    assert all(image.shape == (100, 90) for (image, _), _ in found)
    # a little too long: one piece, the middle, and not two that show almost the same
    (((image, _), start),) = pieces((grey, mask), 210)
    assert image.shape == (210, 90) and start == (0, 20)


def test_a_sheet_never_passes_the_side_the_matcher_takes() -> None:
    """At the Equator half a degree and the margins are 833 px of 75 m, and LoFTR takes 832."""
    official = parse_matcher_profile(
        _load(ROOT / "infra/triage-profiles/triagem-nacional-0.3.0.json")
    )
    step = next(s for s in official.steps if s.matcher_id == "loftr")
    memory = MemoryFile()
    profile = {"driver": "GTiff", "width": 200, "height": 200, "count": 1, "dtype": "uint8",
               "crs": "EPSG:4674", "transform": from_origin(-61.0, 0.5, 0.01, 0.01)}  # fmt: skip
    with memory.open(**profile) as raster:
        raster.write(np.random.default_rng(1).integers(1, 255, (1, 200, 200), np.uint8))
    sheet = {"fid": 1, "mi": "0269", "inom": "x", "bounds": (-60.0, -0.5, -59.5, 0.0)}
    with memory.open() as raster:
        whole = sheet_image(raster, sheet, step.gsd_m, step.margin_km)[0]
        held = sheet_image(raster, sheet, step.gsd_m, step.margin_km, official.max_side_px)[0]
    assert whole.shape == (828, 833) and held.shape == (828, 832)


def test_a_matcher_that_only_fails_stops_the_search() -> None:
    printed = {"mi": "1"}
    for times in range(1, FAILURES):
        _failed(SimpleNamespace(matcher_id="loftr"), printed, "sem memória", times)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="folhas seguidas: sem memória"):
        _failed(SimpleNamespace(matcher_id="loftr"), printed, "sem memória", FAILURES)  # type: ignore[arg-type]
