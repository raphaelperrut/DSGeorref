"""camera-fit refuses a broken homography before reading the DEM (lote de Piracanjuba,
21/12/2026: a homography from 7 inliers in a corner asked the DEM for 53 GiB)."""

import pytest
from dsgeorref_geo.contexts.georeferencing.adapters.camera.command import _plausible
from dsgeorref_geo.contexts.georeferencing.domain.homography.errors import GeoreferencingError


def test_a_footprint_far_larger_than_the_window_is_refused() -> None:
    _plausible((690000.0, -1930000.0, 730000.0, -1900000.0))  # 40 x 30 km
    with pytest.raises(GeoreferencingError, match="implausível"):
        _plausible((-1.0e6, -3.0e6, 2.0e6, 1.0e6))
