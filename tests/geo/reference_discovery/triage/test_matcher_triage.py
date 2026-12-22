"""EPIC-112 Lote 2 (ADR-074 D3, D4): the national triage with the AI matchers.

The world is the one of test_reference_triage.py. The matchers are stand-ins (SIFT, one that
finds nothing, one that fails): what is checked is the order, what each step passes on, the
margin, the budget, the cache and the outputs. The real packs run in the benchmark."""

import json
import sqlite3
from pathlib import Path
from typing import Any

import cv2
import jsonschema
import numpy as np
import pytest
from dsgeorref_geo.contexts.reference_discovery.adapters.triage_matchers import (
    Given,
    matcher_triage_file,
)
from dsgeorref_geo.contexts.reference_discovery.domain.triage import TriageError
from dsgeorref_geo.contexts.reference_discovery.domain.triage.matchers import (
    parse_matcher_profile,
    together,
)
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
