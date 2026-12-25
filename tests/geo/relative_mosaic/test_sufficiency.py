"""Whether the anchors of a relative mosaic are enough, where to place more, and what is done
with the ones that contradict each other (EPIC-100 Lote 1, ADR-076 D6, REQ-ANC-006,
REQ-ANC-007)."""

import io
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.relative_mosaic.adapters.anchors_command import anchors_file
from dsgeorref_geo.contexts.relative_mosaic.adapters.grounding import Grounded, ground
from dsgeorref_geo.contexts.relative_mosaic.adapters.sufficing import Outlook, plan
from dsgeorref_geo.contexts.relative_mosaic.adapters.sufficing_command import anchor_plan_file
from dsgeorref_geo.contexts.relative_mosaic.domain.anchoring import parse_anchoring_profile
from dsgeorref_geo.contexts.relative_mosaic.domain.anchors import Anchor
from dsgeorref_geo.contexts.relative_mosaic.domain.profile import MosaicError
from dsgeorref_geo.contexts.relative_mosaic.domain.sufficiency import (
    conflicts,
    criteria,
    parse_sufficiency_profile,
)
from test_anchoring import _anchors, _delivery, _mosaic, _off, _truth
from test_mosaic_verifier import SIDE, block

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts/contexts/relative_mosaic/geo/mosaico-relativo"
ANCHORING = ROOT / "infra/mosaic-profiles/ancoragem-0.1.0.json"
PROFILE = ROOT / "infra/mosaic-profiles/suficiencia-0.1.0.json"


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _given(names: list[str], edges: list[Any], anchors: dict[str, list[Anchor]]) -> Any:
    profile = parse_anchoring_profile(_json(ANCHORING))
    return edges, anchors, dict.fromkeys(names, (SIDE, SIDE)), 1, profile


def _corners(name: str) -> list[Anchor]:
    """What a person is asked for: a point towards each corner."""
    at = [(u * SIDE, v * SIDE) for u in (0.2, 0.8) for v in (0.2, 0.8)]
    return [Anchor(name, "operator", p, _truth(name, *p), 30.0, "b" * 64) for p in at]


def _outlook(names: list[str], edges: list[Any], held: list[str]) -> tuple[Outlook, Grounded]:
    given = _given(names, edges, {n: _anchors(n) for n in held})
    (part,) = ground(names, given)
    return Outlook(part, given, 10.0), part


def _passes(rows: list[dict[str, Any]]) -> dict[str, bool]:
    return {r["name"]: r["ok"] for r in rows}


def test_anchor_coverage_conditioning_diversity_marginal_gain_and_stop_rule() -> None:
    names, edges = block(1, 16, noise=2.0)
    profile = parse_sufficiency_profile(_json(PROFILE))

    def rows(held: list[str]) -> list[dict[str, Any]]:
        outlook, _ = _outlook(names, edges, held)
        return criteria(outlook.standing([n for n in names if n not in held]), edges, profile)

    # three anchored photos both times: together at one end they are not enough, spread they are
    together, apart = rows(["f00", "f01", "f02"]), rows(["f00", "f07", "f015"])
    assert _passes(together) == {
        "uncertainty": False,
        "coverage": False,
        "conditioning": False,
        "diversity": True,
    }
    assert all(_passes(apart).values())
    assert not _passes(rows(["f00", "f015"]))["diversity"]  # nobody to say which one is wrong

    # the doubt before anybody marks a point is the one there is after: it is not a guess
    outlook, part = _outlook(names, edges, ["f00", "f01"])
    assert outlook.off_m("f015") == pytest.approx(part.uncertainty_m["f015"], rel=1e-6)
    missing = [n for n in names if n not in ("f00", "f01")]
    chosen, why = plan(outlook, missing, profile)
    asked = [c["photo"] for c in chosen]
    assert why == "reached" and 1 <= len(asked) <= 3 and int(asked[0][2:]) > 9
    held = {n: _anchors(n) for n in ("f00", "f01")} | {n: _corners(n) for n in asked}
    (after,) = ground(names, _given(names, edges, held))
    worst = max(after.uncertainty_m[n] for n in missing)
    # not to the metre: two photos side by side say little of the scale, which the others mend
    assert worst == pytest.approx(chosen[-1]["worst_after_m"], rel=0.1)
    assert worst < profile["goal_m"]
    assert max(_off(after, n) for n in names) < 100

    # no better one was left out: each takes away the most doubt of all
    outlook, _ = _outlook(names, edges, ["f00", "f01"])
    taken = {n: outlook.taken(n, missing) for n in missing}
    assert max(taken, key=lambda n: taken[n]) == asked[0]

    # it stops when another would not help, and when it is as much as one asks at a time
    outlook, _ = _outlook(names, edges, ["f00", "f07", "f015"])
    rest = [n for n in names if n not in outlook.held]
    assert plan(outlook, rest, profile) == ([], "reached")
    hard = profile | {"goal_m": 1.0, "min_gain": 0.9}
    assert plan(outlook, rest, hard) == ([], "no_gain")
    outlook, _ = _outlook(names, edges, ["f00", "f01"])
    chosen, why = plan(outlook, missing, profile | {"goal_m": 1.0, "min_gain": 0.0, "max_new": 2})
    assert why == "limit" and len(chosen) == 2
    # of few photos it never asks for all: something must be left to place
    small, few = block(1, 3)
    outlook, _ = _outlook(small, few, ["f00", "f02"])
    assert plan(outlook, ["f01"], profile) == ([], "reached")


def test_a_part_nothing_holds_is_told_where_to_begin() -> None:
    names, edges = block(1, 16, noise=2.0)
    profile = parse_sufficiency_profile(_json(PROFILE))
    given = _given(names, edges, {})
    (part,) = ground(names, given)
    outlook = Outlook(part, given, 10.0)
    assert outlook.standing(names).worst_m is None
    chosen, why = plan(outlook, names, profile)
    assert why == "reached" and chosen[0]["worst_before_m"] is None
    asked = [c["photo"] for c in chosen]
    _, after = _outlook(names, edges, asked)
    left = [n for n in names if n not in asked]
    worst = max(after.uncertainty_m[n] for n in left)
    # the frame of the mosaic stands for the ground, which nobody knows yet
    assert worst == pytest.approx(chosen[-1]["worst_after_m"], rel=0.25)
    assert max(_off(after, n) for n in names) < 150


def test_anchor_uncertainty_robust_weighting_conflict_quarantine_and_split() -> None:
    names, edges = block(2, 8, noise=2.0)
    # the kind of an anchor is its uncertainty: a surer one leaves less doubt around it
    sure = _given(names, edges, {n: _anchors(n) for n in ("f00", "f16")})
    unsure = _given(names, edges, {n: _anchors(n, "reviewable") for n in ("f00", "f16")})
    (first,), (second,) = ground(names, sure), ground(names, unsure)
    assert second.uncertainty_m["f00"] > first.uncertainty_m["f00"]
    # and confidence has a floor: a hundred points on a photo say no more than nine
    many = {n: [a for a in _anchors(n) for _ in range(12)] for n in ("f00", "f16")}
    (third,) = ground(names, _given(names, edges, many))
    assert third.uncertainty_m["f00"] == pytest.approx(first.uncertainty_m["f00"], rel=0.02)

    # one that disagrees a little weighs less, and it is told how much; it is not averaged in
    held = {n: _anchors(n) for n in ("f00", "f03", "f07", "f12", "f16")}
    held["f03"] = _anchors("f03", east=150.0)
    given = _given(names, edges, held)
    (part,) = ground(names, given)
    assert "f03" in part.anchored and not part.quarantined
    told = {r["photo"]: r for r in Outlook(part, given, 10.0).anchored()}
    assert told["f03"]["weight"] == min(r["weight"] for r in told.values()) < 0.97
    assert told["f03"]["sigmas"] == max(r["sigmas"] for r in told.values())

    # one that is wrong leaves, by name; two that contradict each other are both left out
    held["f03"] = _anchors("f03", east=3000.0)
    (part,) = ground(names, _given(names, edges, held))
    (row,) = conflicts(part.anchored, part.quarantined, 1)
    assert row["type"] == "outlier" and row["photos"] == ["f03"] and row["sigmas"] > 1.5
    assert max(_off(part, n) for n in names) < 100
    pair = {"f00": _anchors("f00"), "f07": _anchors("f07", east=5000.0)}
    (part,) = ground(names, _given(names, edges, pair))
    (row,) = conflicts([], part.quarantined, 1)
    assert row["type"] == "tie" and sorted(row["photos"]) == ["f00", "f07"] and not part.to_ground
    assert [c["type"] for c in conflicts(["f00"], [], 2)] == ["split"]
    assert conflicts(["f00"], [], 1) == []


def _plan(folder: Path, verdicts: dict[str, str], cols: int = 12) -> tuple[Any, Any, int]:
    mosaic = _mosaic(folder / "m", cols=cols)
    anchors = folder / "ancoras.json"
    if verdicts:
        options: dict[str, Any] = {"delivery": [_delivery(folder / "entrega", verdicts)]}
    else:
        options = {}
    anchors_file(mosaic, options | {"profile": ANCHORING, "out": anchors})
    out, report = folder / "plano.json", io.StringIO()
    args = ["ops", "relative-mosaic-anchor-plan", str(mosaic), "--anchors", str(anchors)]
    args += ["--profile", str(ANCHORING), "--sufficiency", str(PROFILE), "--out", str(out)]
    args += [] if verdicts else ["--gsd-m", "5"]
    code = cli.main(args, env={}, out=report)
    document = _json(out)
    jsonschema.validate(document, _json(CONTRACT / "anchor-plan.schema.json"))
    return document, json.loads(report.getvalue()), code


def test_the_command_says_where_to_place_points_and_changes_nothing(tmp_path: Path) -> None:
    document, report, code = _plan(tmp_path / "a", {"f00": "accepted", "f01": "accepted"})
    (part,) = document["parts"]
    assert code == 3 and part["verdict"] == "mark" and document["role"] == "advice"
    assert report["mark"] == [n["photo"] for n in part["next"]] and part["stop"] == "reached"
    assert document["alone"] == ["solta"]  # no other photo can help this one
    assert [a["photo"] for a in part["anchored"]] == ["f00", "f01"]
    # nothing delivered yet: it needs the size of a pixel, and says where to begin
    document, _, code = _plan(tmp_path / "b", {})
    assert code == 3 and document["parts"][0]["next"][0]["worst_before_m"] is None

    mosaic, anchors = tmp_path / "b/m", tmp_path / "b/ancoras.json"
    options = {"anchors": anchors, "profile": ANCHORING, "sufficiency": PROFILE}
    before = anchors.read_bytes()
    report, code = anchor_plan_file(mosaic, options | {"out": tmp_path / "x.json"})
    assert code == 1 and "--gsd-m" in report["problems"][0]
    for bad in ({"gsd_m": 0.0}, {"out": anchors}, {"anchors": tmp_path / "a/ancoras.json"}):
        given = {"out": tmp_path / "x.json", "gsd_m": 5.0} | bad
        other = _mosaic(tmp_path / "c", cols=5) if "anchors" in bad else mosaic
        assert anchor_plan_file(other, options | given)[1] == 1
    assert anchors.read_bytes() == before and not (tmp_path / "x.json").exists()


def test_with_every_photo_delivered_there_is_nothing_to_ask(tmp_path: Path) -> None:
    document, _, _ = _plan(tmp_path, {f"f0{k}": "accepted" for k in range(6)}, cols=6)
    (part,) = document["parts"]
    assert part["verdict"] == "nothing_to_place" and part["next"] == []


def test_the_profile_of_sufficiency_is_checked() -> None:
    profile = _json(PROFILE)
    jsonschema.validate(profile, _json(CONTRACT / "sufficiency-profile.schema.json"))
    for change in ({"max_new": 2.5}, {"goal_m": 0}, {"schema_version": "2.0.0"}, {"other": 1}):
        with pytest.raises(MosaicError):
            parse_sufficiency_profile(profile | change)


def test_the_benchmark_shows_the_plan_beats_chance() -> None:
    measured = _json(ROOT / "infra/benchmarks/mosaics/benchmark-epic-100-suficiencia.json")
    assert sum(c["photos"] for c in measured["components"]) == 103
    for row in measured["components"]:
        planned, chance = row["planned"], row["random_same_number"]
        assert planned["outside_window"] == 0
        assert (
            planned["worst_median_m"] < chance["worst_median_m"] < row["before"]["worst_median_m"]
        )
        assert planned["worst_max_m"] < chance["worst_max_m"]


def test_the_lot_says_at_the_end_where_points_would_help_and_never_stops_for_it() -> None:
    script = (ROOT / "infra/lots/lote-completar.ps1").read_text(encoding="utf-8")
    assert script.count("try { Aconselhar } catch {") == 1
    assert script.index('Ops "lot-readme"') < script.index("try { Aconselhar }")
    assert script.index("if ($Ajuste) {\n        try { Aconselhar }")
