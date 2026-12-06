"""EPIC-022 Lote 4: footprint coverage of a window (polygon clipping)."""

import pytest
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.search_evaluation import _coverage

SQUARE = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
DIAMOND = [(5.0, 0.0), (10.0, 5.0), (5.0, 10.0), (0.0, 5.0)]


@pytest.mark.parametrize(
    ("polygon", "box", "share"),
    [
        (SQUARE, (-1.0, -1.0, 11.0, 11.0), 1.0),  # all inside
        (SQUARE, (5.0, -1.0, 11.0, 11.0), 0.5),  # right half
        (SQUARE, (5.0, 5.0, 20.0, 20.0), 0.25),  # one quadrant
        (SQUARE, (20.0, 20.0, 30.0, 30.0), 0.0),  # outside
        (DIAMOND, (0.0, 0.0, 5.0, 5.0), 0.25),  # a rotated footprint
    ],
)
def test_coverage_is_the_share_of_the_footprint_inside_the_window(polygon, box, share) -> None:
    assert _coverage(polygon, box) == pytest.approx(share, abs=1e-3)
