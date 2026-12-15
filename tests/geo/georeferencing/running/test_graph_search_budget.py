"""EPIC-055 Lote 3: how a dependent spends its budget with --mosaic (graph_search.py),
with the attempt itself replaced, so the rule is seen alone: the mosaic first, counted as
one attempt; if it is not verified, each neighbour alone while the budget lasts; a
neighbour of the mosaic with no attempt of its own left stays `tried`, never
`not_examined`, and the others are `not_examined` (REQ-DIS-002)."""

from pathlib import Path

import pytest
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import graph_search as gs
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.bootstrap_attempt import Photo
from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

SIZE = 100.0


def _photo(name: str, x: float, verdict_ok: bool = False) -> Photo:
    candidate = {
        "status": "estimated",
        "homography": [[1.0, 0.0, x], [0.0, -1.0, 1000.0], [0.0, 0.0, 1.0]],
        "target": {"width": SIZE, "height": SIZE},
        "reference": {"crs": "EPSG:32723"},
    }
    return Photo(name, f"alvo-{name}", "ref", Path(f"{name}.tif"), "0" * 64, 2.5, candidate)


def _edge(dependent: Photo, references: list[Photo], verified: bool) -> g.Edge:
    names = [r.pair_id for r in references]
    evidence = g.Evidence("1" * 64, "2" * 64, "accepted" if verified else "rejected", 5.0, 0.8, 0.5)
    return g.Edge(
        f"{dependent.pair_id}--{'+'.join(names)}", "intra", dependent.pair_id, names[0],
        "verified" if verified else "refused", "sgv_accepted" if verified else "sgv_rejected:x",
        None, evidence, mosaic=tuple(names[1:]),
    )  # fmt: skip


@pytest.fixture
def lot(monkeypatch: pytest.MonkeyPatch) -> dict[str, Photo]:
    """Seeds s1..s3 overlap the dependent d by less and less; only s3 alone works."""
    photos = {
        "d": _photo("d", 0.0),
        "s1": _photo("s1", 10.0),
        "s2": _photo("s2", 30.0),
        "s3": _photo("s3", 60.0),
    }
    calls: list[str] = []

    def attempt(dependent: Photo, references: list[Photo], _settings: object) -> g.Edge:
        calls.append("+".join(r.pair_id for r in references))
        return _edge(dependent, references, [r.pair_id for r in references] == ["s3"])

    monkeypatch.setattr(gs, "attempt", attempt)
    photos["calls"] = calls  # type: ignore[assignment]
    return photos


def _search(lot: dict, profile: g.GraphProfile) -> gs.Found:
    photos = {k: v for k, v in lot.items() if k != "calls"}
    return gs.search(photos, ["s1", "s2", "s3"], ["d"], (None, profile, gs.Hints()))  # type: ignore[arg-type]


def test_a_refused_mosaic_leaves_its_neighbours_tried_when_the_budget_ends(lot: dict) -> None:
    found = _search(lot, g.GraphProfile(attempts_per_photo=2, mosaic=True))
    assert lot["calls"] == ["s1+s2+s3", "s1"]  # the mosaic, then s1 alone; no budget for more
    states = {c.node: (c.state, c.reason) for c in found.searches["d"]}
    assert states == {"s1": ("tried", None), "s2": ("tried", None), "s3": ("tried", None)}
    g.check_searches(found.searches, found.edges, g.GraphProfile(attempts_per_photo=2, mosaic=True))


def test_without_the_mosaic_the_budget_leaves_the_last_unexamined(lot: dict) -> None:
    profile = g.GraphProfile(attempts_per_photo=2)
    found = _search(lot, profile)
    assert lot["calls"] == ["s1", "s2"]
    states = {c.node: (c.state, c.reason) for c in found.searches["d"]}
    assert states["s3"] == ("not_examined", "budget_photo")
    g.check_searches(found.searches, found.edges, profile)


def test_a_verified_mosaic_ends_the_turn(lot: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def attempt(dependent: Photo, references: list[Photo], _settings: object) -> g.Edge:
        calls.append("+".join(r.pair_id for r in references))
        return _edge(dependent, references, len(references) > 1)

    monkeypatch.setattr(gs, "attempt", attempt)
    found = _search(lot, g.GraphProfile(mosaic=True))
    assert calls == ["s1+s2+s3"] and found.edges[0].chosen
    assert {c.state for c in found.searches["d"]} == {"tried"}
