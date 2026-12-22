"""EPIC-059 Lote 6c: the cascade of reference sources (ADR-068 D16, D17) in the domain."""

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.reference_discovery.domain import scenes as sc
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import cascade as cs

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SEARCH = ROOT / "contracts/contexts/reference_discovery/geo/busca-espacotemporal"
PROFILES = ROOT / "infra/discovery-profiles"
SHA = "a" * 64


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _a(round_: int, source: str, verdict: str, p50: float | None) -> cs.Attempt:
    return cs.Attempt(round_, source, f"par-{source}-{round_}", verdict, p50)


def _cascade() -> dict[str, Any]:
    """The example: the AST-10 validation lot as the Owner's run of 17/12/2026 left it after
    the Landsat TM (11797 accepted; 11790 and 11791 reviewable), with an illustrative SPOT
    round over the two reviewable ones."""
    rounds = [{"round": 1, "manifest_sha256": SHA, "sgv_profile": {
                   "profile_id": "sgv-aerofoto-historica", "profile_version": "0.3.0",
                   "sha256": "b" * 64}},
              {"round": 2, "manifest_sha256": "c" * 64, "sgv_profile": {
                   "profile_id": "sgv-aerofoto-historica", "profile_version": "0.3.0",
                   "sha256": "b" * 64}}]  # fmt: skip
    attempts = {
        "ast10-11790": [cs.Attempt(1, "landsat-tm", "ast10-11790-positivo-landsat-tm",
                                   "reviewable", 31.0),
                        cs.Attempt(2, "spot-xs", "ast10-11790-positivo-spot-xs", "accepted",
                                   22.0)],
        "ast10-11791": [cs.Attempt(1, "landsat-tm", "ast10-11791-positivo-landsat-tm",
                                   "reviewable", 40.0),
                        cs.Attempt(2, "spot-xs", "ast10-11791-positivo-spot-xs", "rejected",
                                   None)],
        "ast10-11797": [cs.Attempt(1, "landsat-tm", "ast10-11797-positivo-landsat-tm",
                                   "accepted", 18.0)],
    }  # fmt: skip
    return cs.cascade_document("ast10-validation-protected-2", rounds, attempts)


def test_the_attempt_that_counts_is_the_best_verdict_then_the_smallest_error() -> None:
    """D17: accepted before reviewable; within a verdict, the smaller transfer error; on a
    tie, the earlier round; rejected never counts; the ground truth is not an input."""
    late_accept = _a(3, "landsat-mss", "accepted", 60.0)
    assert cs.choose([_a(1, "landsat-tm", "reviewable", 5.0), late_accept]) == late_accept
    better = _a(2, "spot-xs", "reviewable", 20.0)
    assert cs.choose([_a(1, "landsat-tm", "reviewable", 30.0), better]) == better
    first = _a(1, "landsat-tm", "accepted", 20.0)
    assert cs.choose([_a(2, "spot-xs", "accepted", 20.0), first]) == first
    assert cs.choose([_a(1, "landsat-tm", "reviewable", None), better]) == better
    assert cs.choose([_a(1, "landsat-tm", "rejected", 1.0)]) is None
    assert cs.choose([]) is None


def test_the_next_round_keeps_what_was_not_resolved_without_its_sources() -> None:
    """D16: an accepted photo is never redone; one no chosen scene covered has nothing left;
    the others go on, each excluding the sources it tried (and those excluded before)."""
    photos = [{"photo_id": p, "area": {"kind": "bbox", "bounds": [0, 0, 1, 1]},
               "uncertainty_m": 0.0, "exclude_sources": ["cbers4a-wpm-pan"]}
              for p in ("aceita", "revisavel", "descoberta")]  # fmt: skip
    tried = {"aceita": ["landsat-tm"], "revisavel": ["landsat-tm"], "descoberta": []}
    kept, dropped = cs.next_photos(photos, tried, {"aceita"})
    assert [(p["photo_id"], p["exclude_sources"]) for p in kept] == [
        ("revisavel", ["cbers4a-wpm-pan", "landsat-tm"])]  # fmt: skip
    assert [d["photo_id"] for d in dropped] == ["aceita", "descoberta"]
    assert dropped[0]["reason"].startswith("aceita pelo SGV")


def test_the_cascade_document_records_every_attempt_and_its_choice() -> None:
    document = _cascade()
    jsonschema.validate(document, _load(SEARCH / "reference-cascade.schema.json"))
    assert document == _load(SEARCH / "examples/reference-cascade.example.json")
    assert cs.parse_cascade(document) == document
    chosen = {p["photo_id"]: p["chosen"] for p in document["photos"]}
    assert chosen["ast10-11790"]["source_id"] == "spot-xs"  # accepted beats reviewable
    assert chosen["ast10-11791"]["source_id"] == "landsat-tm"  # rejected never counts
    assert document["summary"] == {"photos": 3, "accepted": 2, "reviewable": 1,
                                   "without_result": 0,
                                   "by_source": {"landsat-tm": 2, "spot-xs": 1}}  # fmt: skip


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["photos"][1].update(chosen={**d["photos"][1]["chosen"], "round": 2}),
        lambda d: d["photos"][2]["attempts"][0].update(verdict="rejected"),
        lambda d: d["photos"][0]["attempts"][0].update(round=7),
        lambda d: d["rounds"][1].update(round=3),
        lambda d: d["summary"].update(accepted=3),
        lambda d: d.update(schema_version="2.0.0"),
    ],
)
def test_a_cascade_whose_choice_was_not_made_by_the_rule_is_refused(change: Any) -> None:
    document = _cascade()
    change(document)
    with pytest.raises(sc.SceneError):
        cs.parse_cascade(document)


def test_the_profile_tries_one_source_after_the_other_without_the_gls1975() -> None:
    """D16, D19 (17/12/2026): CBERS-4A, then Landsat TM (strict, then relaxed), then SPOT,
    then Landsat MSS, each in a step of its own; the GLS1975 is left out of the cascade (only
    the national screening of a lot of unknown area uses it, EPIC-098)."""
    profile = sc.parse_source_profile(_load(PROFILES / "busca-espacotemporal-0.3.0.json"))
    assert [s.sources for s in profile.steps] == [
        ("cbers4a-wpm-pan",), ("landsat-tm",), ("landsat-tm",), ("spot-pan", "spot-xs"),
        ("landsat-mss",)]  # fmt: skip
    assert "gls1975" not in {s for step in profile.steps for s in step.sources}


def test_the_profile_0_5_takes_spot_scenes_until_the_end_of_the_archive_range() -> None:
    """EPIC-112 (Owner, 22/12/2026): SPOT 1 to 4 scenes enter by their recording date, up to
    the last year declared; nothing else changed from 0.4.0."""
    old, new = (_load(PROFILES / f"busca-espacotemporal-{v}.json") for v in ("0.4.0", "0.5.0"))
    profile = sc.parse_source_profile(new)
    years = {s.source_id: s.years for s in profile.sources}
    assert years["spot-pan"] == years["spot-xs"]
    spot = [s for s in new["sources"] if s["source_id"].startswith("spot-")]
    assert [s["years"][1] - s["years"][0] for s in spot] == [22, 22]
    for document in (old, new):
        document.pop("profile_version")
        for source in document["sources"]:
            if source["source_id"].startswith("spot-"):
                source.pop("years")
    assert old == new
