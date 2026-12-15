"""EPIC-055 Lotes 3 and 4: how a dependent spends its budget with --mosaic
(graph_search.py), with the attempt itself replaced, so the rule is seen alone. The order
is the Owner's (Lote 4): each neighbour alone, while the budget per photo lasts; only when
none of those was verified, one mosaic of the neighbours, the last resort, outside the
budget per photo and within the total; its neighbours become `tried` (REQ-DIS-002)."""

from dataclasses import replace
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


def test_the_mosaic_comes_after_every_attempt_alone(lot: dict) -> None:
    """s1 and s2 alone fail and the budget leaves s3; then the mosaic of all three, which
    takes up s3 too (it becomes `tried`)."""
    profile = g.GraphProfile(attempts_per_photo=2, mosaic=True)
    found = _search(lot, profile)
    assert lot["calls"] == ["s1", "s2", "s1+s2+s3"]
    states = {c.node: (c.state, c.reason) for c in found.searches["d"]}
    assert states == {"s1": ("tried", None), "s2": ("tried", None), "s3": ("tried", None)}
    assert found.edges[-1].mosaic == ("s2", "s3") and found.waves[-1]["stage"] == "mosaic"
    g.check_searches(found.searches, found.edges, profile)


def test_a_verified_attempt_alone_never_gets_a_mosaic(lot: dict) -> None:
    found = _search(lot, g.GraphProfile(mosaic=True))
    assert lot["calls"] == ["s1", "s2", "s3"] and not any(e.mosaic for e in found.edges)


def test_the_mosaic_counts_in_the_total(lot: dict) -> None:
    profile = g.GraphProfile(attempts_total=2, mosaic=True)
    found = _search(lot, profile)
    assert lot["calls"] == ["s1", "s2"]
    states = {c.node: (c.state, c.reason) for c in found.searches["d"]}
    assert states["s3"] == ("not_examined", "budget_total")
    g.check_searches(found.searches, found.edges, profile)


def test_without_the_mosaic_the_budget_leaves_the_last_unexamined(lot: dict) -> None:
    profile = g.GraphProfile(attempts_per_photo=2)
    found = _search(lot, profile)
    assert lot["calls"] == ["s1", "s2"]
    states = {c.node: (c.state, c.reason) for c in found.searches["d"]}
    assert states["s3"] == ("not_examined", "budget_photo")
    g.check_searches(found.searches, found.edges, profile)


def test_the_graph_refuses_a_mosaic_out_of_its_place() -> None:
    """Fail-closed: a mosaic beside a verified attempt alone, or a second mosaic, is
    refused; the budget per photo counts the attempts alone only."""
    d, s1, s2 = _photo("d", 0.0), _photo("s1", 10.0), _photo("s2", 30.0)
    alone_ok, alone_no = _edge(d, [s1], True), _edge(d, [s2], False)
    mosaic = _edge(d, [s1, s2], True)
    profile = g.GraphProfile(attempts_per_photo=1, mosaic=True)
    tried = (g.Candidate("s1", ("overlap",), None, 0.9, "tried"),)
    both = (*tried, g.Candidate("s2", ("overlap",), None, 0.7, "tried"))
    with pytest.raises(g.GraphError, match="último recurso"):
        g.check_searches({"d": both}, [alone_ok, mosaic], g.GraphProfile(mosaic=True))
    second = replace(mosaic, edge_id="d--s2+s1", target="s2", mosaic=("s1",))
    with pytest.raises(g.GraphError, match="mais de um mosaico"):
        g.check_searches({"d": both}, [mosaic, second], profile)
    g.check_searches({"d": both}, [replace(alone_no, target="s1"), mosaic], profile)
