"""EPIC-054 Lote 4: provisional components against the true footprints (ADR-064, D9)."""

import pytest
from dsgeorref_geo.contexts.reference_discovery.domain import provisional as p
from dsgeorref_geo.contexts.reference_discovery.domain.provisional.evaluation import (
    evaluate,
    overlap,
)

SQUARE = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]


def moved(dx: float, dy: float = 0.0, quad=SQUARE):
    return [(x + dx, y + dy) for x, y in quad]


@pytest.mark.parametrize(
    ("other", "share"),
    [
        (moved(5), 0.5),
        (moved(5)[::-1], 0.5),  # the other way round
        (moved(20), 0.0),
        ([(2.0, 2.0), (4.0, 2.0), (4.0, 4.0), (2.0, 4.0)], 1.0),  # inside: all of the smaller
        ([(5.0, -5.0), (15.0, 5.0), (5.0, 15.0), (-5.0, 5.0)], 1.0),  # a diamond over it
    ],
)
def test_the_overlap_of_two_footprints(other, share: float) -> None:
    assert overlap(SQUARE, other) == pytest.approx(share, abs=1e-9)


def test_links_components_and_strips_against_the_truth() -> None:
    """Strip A: a1, a2, a3 in a row (a1-a3 do not overlap); strip B: b1 beside a1 (they
    overlap: never neighbours, different strips). The clues joined a1-a2 and, wrongly,
    a3-b1; a2-a3 was missed."""
    photos = tuple(p.Photo(n, n, f"{n}.tif") for n in ("a1", "a2", "a3", "b1"))
    clue = p.Clue
    links = (
        p.Link("a1", "a2", (clue("sequence", 1.0, False, "x"), clue("footprint", 1.0, False, "x"))),
        p.Link("a2", "a3", (clue("sequence", 1.0, False, "x"),)),
        p.Link("a3", "b1", (clue("visual", 1.0, False, "x"), clue("footprint", 1.0, False, "x"))),
        p.Link("a1", "b1", (clue("metadata", 0.0, True, "faixa"),)),
    )
    weights = (("sequence", 0.3), ("metadata", 0.3), ("footprint", 0.3), ("visual", 0.1))
    profile = p.ComponentsProfile("t", "0", weights, 0.4)
    head = {
        "components_id": "t",
        "created_at": "x",
        "input": {"kind": "manifest", "sha256": "a" * 64},
        "previous": None,
        "profile_sha256": "b" * 64,
        "budget": {"visual_examined": 1, "visual_not_examined": 0},
    }
    read = p.parse_components(p.components_document(head, profile, photos, links, ()))
    footprints = {"a1": SQUARE, "a2": moved(6), "a3": moved(12), "b1": moved(0, 8)}
    strips = {"a1": "A", "a2": "A", "a3": "A", "b1": "B"}
    report = evaluate(read, footprints, strips, 0.2)
    assert report["true_neighbours"] == 2 and report["overlaps_across_strips"] == 1
    assert report["links"] == {"joined": 2, "precision": 0.5, "recall": 0.5}
    assert report["components"]["recall"] == 0.5 and report["components"]["sizes"] == [2, 2]
    assert report["different_strips_together"] == [["a3", "b1"]]
    assert report["missed"] == [{"a": "a2", "b": "a3", "overlap": 0.4}]
    assert report["wrongly_together"] == [{"a": "a3", "b": "b1", "overlap": 0.0}]
    sources = report["sources"]
    assert sources["sequence"]["precision"] == 1.0 and sources["visual"]["precision"] == 0.0
    assert sources["metadata"] == {
        "pairs": 0,
        "precision": None,
        "conflicts": 1,
        "conflicts_truly_apart": 1,
    }


def test_the_report_is_plain_json_with_numpy_footprints() -> None:
    """Footprints come from numpy (the ground truth's homography); pairs under the overlap
    used to leak numpy integers into the report (AST-10 run of 14/12/2026)."""
    import json

    import numpy as np

    photos = tuple(p.Photo(n, n, f"{n}.tif") for n in ("a1", "a2", "a3"))
    weights = (("sequence", 0.3), ("metadata", 0.3), ("footprint", 0.3), ("visual", 0.1))
    profile = p.ComponentsProfile("t", "0", weights, 0.4)
    head = {
        "components_id": "t",
        "created_at": "x",
        "input": {"kind": "manifest", "sha256": "a" * 64},
        "previous": None,
        "profile_sha256": "b" * 64,
        "budget": {"visual_examined": 0, "visual_not_examined": 0},
    }
    read = p.parse_components(p.components_document(head, profile, photos, (), ()))
    footprints = {
        n: [tuple(c) for c in np.array(moved(dx))] for n, dx in (("a1", 0), ("a2", 5), ("a3", 9))
    }
    strips = {"a1": "A", "a2": "A", "a3": "B"}
    report = evaluate(read, footprints, strips, 0.2)
    # a3 (another strip) overlaps a1 by 10%: under the share, the case that leaked.
    assert json.loads(json.dumps(report))["true_neighbours"] == 1
