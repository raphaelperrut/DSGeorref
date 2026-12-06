"""EPIC-023 Lote 2: raster reading, preparation, tiled RootSIFT and putative matches."""

import dataclasses
from pathlib import Path

import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.georeferencing.adapters.raster.reading import (
    read_reference,
    read_target,
    to_corner,
)
from dsgeorref_geo.contexts.georeferencing.adapters.vision.correspondences import correspondences
from dsgeorref_geo.contexts.georeferencing.adapters.vision.features import (
    Features,
    detect,
    rootsift,
)
from dsgeorref_geo.contexts.georeferencing.adapters.vision.matching import match
from dsgeorref_geo.contexts.georeferencing.adapters.vision.preparation import (
    reference_mask,
    target_mask,
)
from dsgeorref_geo.contexts.georeferencing.domain.homography import (
    GeoreferencingError,
    MapFrame,
    MatchingProfile,
)
from rasterio.enums import ColorInterp
from rasterio.transform import from_origin

UTM = MapFrame("EPSG:32723")
TARGET_GSD = 2.5


def _run(pair, profile: MatchingProfile, seed: int = 7):
    gsd = profile.preparation.working_gsd_m
    target = read_target(pair.target, TARGET_GSD, gsd)
    reference = read_reference(pair.reference, UTM, pair.bounds, gsd)
    return correspondences(target, reference, profile, seed)


def test_matches_land_where_the_known_geometry_says(pair, profile) -> None:
    found = _run(pair, profile)
    assert len(found) >= 60 and found.target_features > len(found)
    error = np.hypot(*(found.reference_map - pair.truth(found.target_pixels)).T)
    assert np.mean(error < 12.0) > 0.85  # three working pixels of 4 m
    assert np.median(error) < 4.0  # the half-pixel bookkeeping is right


def test_same_inputs_same_matches_and_seed_is_used(pair, profile) -> None:
    first, second = _run(pair, profile, 7), _run(pair, profile, 7)
    assert np.array_equal(first.target_working, second.target_working)
    assert np.array_equal(first.reference_map, second.reference_map)


def test_flann_agrees_with_the_brute_force_oracle(pair, profile) -> None:
    oracle = dataclasses.replace(
        profile, matching=dataclasses.replace(profile.matching, index="brute_force")
    )
    fast, exact = _run(pair, profile), _run(pair, oracle)
    a = {tuple(p) for p in np.round(fast.target_working, 3)}
    b = {tuple(p) for p in np.round(exact.target_working, 3)}
    assert len(a & b) / len(a | b) > 0.9


def _features(xy, descriptors) -> Features:
    return Features(np.asarray(xy, np.float64), np.asarray(descriptors, np.float32))


def _onehot(n: int, i: int, scale: float = 1.0):
    v = np.zeros(n, np.float32)
    v[i] = scale
    return v


def _profile(profile, **changes) -> object:
    return dataclasses.replace(profile.matching, index="brute_force", **changes)


def test_ratio_test_drops_ambiguous_matches(profile) -> None:
    tied = _onehot(128, 1) + 0.025 * _onehot(128, 2)  # as close to both of its candidates
    a = _features([(10, 10), (20, 20)], [_onehot(128, 0), tied])
    near = _onehot(128, 1) + 0.05 * _onehot(128, 2)
    b = _features([(1, 1), (2, 2), (3, 3)], [_onehot(128, 0), _onehot(128, 1), near])
    found = match(a, b, (100, 100), _profile(profile, reciprocal=False), 0)
    assert found.target.tolist() == [0] and found.reference.tolist() == [0]


def test_reciprocal_and_unique_keep_one_to_one(profile) -> None:
    a = _features(
        [(10, 10), (60, 60)], [_onehot(128, 0), 0.9 * _onehot(128, 0) + 0.2 * _onehot(128, 3)]
    )
    b = _features([(1, 1), (2, 2)], [_onehot(128, 0), _onehot(128, 5)])
    loose = match(a, b, (100, 100), _profile(profile, reciprocal=False, unique=False, ratio=1.0), 0)
    assert loose.reference.tolist() == [0, 0]
    assert match(
        a, b, (100, 100), _profile(profile, reciprocal=True, unique=False, ratio=1.0), 0
    ).target.tolist() == [0]
    assert match(
        a, b, (100, 100), _profile(profile, reciprocal=False, unique=True, ratio=1.0), 0
    ).target.tolist() == [0]


def test_spatial_quota_keeps_the_best_per_cell(profile) -> None:
    n = 6
    a = _features([(5 + i, 5) for i in range(n)], [_onehot(128, i) for i in range(n)])
    b = _features([(i, i) for i in range(n)], [_onehot(128, i, 1 + 0.01 * i) for i in range(n)])
    capped = match(a, b, (100, 100), _profile(profile, spatial_quota=(2, 2)), 0)
    assert capped.target.tolist() == [0, 1]  # one cell, the two closest descriptors


def test_too_few_features_give_no_match(profile) -> None:
    one = _features([(1, 1)], [_onehot(128, 0)])
    assert len(match(one, one, (10, 10), profile.matching, 0)) == 0


def test_detection_respects_mask_tiles_and_cap(pair, profile) -> None:
    target = read_target(pair.target, TARGET_GSD, profile.preparation.working_gsd_m)
    mask = target_mask(target.valid, 0.25)
    found = detect(target.gray, mask, 256, 16, 15)
    rows, cols = target.gray.shape
    border = int(0.25 * min(rows, cols))
    assert len(found) > 0
    assert (found.xy[:, 0] >= border - 1).all() and (found.xy[:, 1] >= border - 1).all()
    tiles = {(int(x // 256), int(y // 256)) for x, y in found.xy}
    assert len(found) <= 15 * len(tiles)
    assert np.allclose(np.square(found.descriptors).sum(axis=1), 1.0, atol=1e-3)  # RootSIFT


def test_rootsift_is_the_square_root_of_l1_normalised_sift() -> None:
    sift = np.array([[4.0, 0.0, 12.0]], np.float32)
    assert np.allclose(rootsift(sift), [[0.5, 0.0, np.sqrt(0.75)]])


def test_reference_mask_erodes_away_from_nodata() -> None:
    valid = np.ones((20, 20), bool)
    valid[:, :5] = False
    mask = reference_mask(valid, 5)
    assert not mask[:, :7].any() and mask[10, 10] == 255
    assert (reference_mask(valid, 0) == valid * 255).all()


def _tif(path: Path, data: np.ndarray, **extra) -> Path:
    count = data.shape[0]
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=data.shape[2],
        height=data.shape[1],
        count=count,
        dtype=str(data.dtype),
        crs="EPSG:32723",
        transform=from_origin(200000.0, 8500000.0, 2.0, 2.0),
        **extra,
    ) as out:
        out.write(data)
        if "photometric" in extra:
            out.colorinterp = [ColorInterp.red, ColorInterp.green, ColorInterp.blue]
        elif count > 1:
            out.colorinterp = [ColorInterp.gray] + [ColorInterp.undefined] * (count - 1)
    return path


def test_rgb_becomes_visible_luma_and_undeclared_bands_are_refused(tmp_path: Path) -> None:
    rgb = np.zeros((3, 64, 64), np.uint8)
    rgb[0], rgb[1], rgb[2] = 100, 200, 50
    image = read_target(_tif(tmp_path / "rgb.tif", rgb, photometric="RGB"), 2.0, 2.0)
    assert image.gray[0, 0] == round(0.299 * 100 + 0.587 * 200 + 0.114 * 50)
    four = np.ones((4, 64, 64), np.uint8)
    with pytest.raises(GeoreferencingError, match="vermelho, verde e azul"):
        read_target(_tif(tmp_path / "four.tif", four), 2.0, 2.0)


def test_16_bit_is_stretched_and_outside_the_raster_is_invalid(tmp_path: Path) -> None:
    data = np.linspace(1000, 3000, 64 * 64).reshape(1, 64, 64).astype(np.uint16)
    path = _tif(tmp_path / "pan.tif", data, nodata=0)
    window = read_reference(path, UTM, (200000.0 - 64, 8500000.0 - 128, 200128.0, 8500000.0), 2.0)
    assert window.gray.shape == (64, 96)
    assert not window.valid[:, :32].any() and window.valid[:, 32:].all()
    assert window.gray[window.valid].min() == 0 and window.gray[window.valid].max() == 255


def test_reference_mapping_uses_pixel_corners(tmp_path: Path) -> None:
    path = _tif(tmp_path / "ref.tif", np.full((1, 64, 64), 9, np.uint8))
    window = read_reference(path, UTM, (200000.0, 8499872.0, 200128.0, 8500000.0), 4.0)
    first_centre = np.array([[0.0, 0.0]])
    assert window.to_map(to_corner(first_centre)).tolist() == [[200002.0, 8499998.0]]
    assert window.to_map(np.array([[0.0, 0.0]])).tolist() == [[200000.0, 8500000.0]]


def test_reference_crs_must_match_the_declared_frame(tmp_path: Path) -> None:
    path = _tif(tmp_path / "ref.tif", np.full((1, 32, 32), 9, np.uint8))
    with pytest.raises(GeoreferencingError, match="CRS"):
        read_reference(
            path, MapFrame("EPSG:31983"), (200000.0, 8499936.0, 200064.0, 8500000.0), 2.0
        )


def test_target_scale_follows_the_size_ratio(pair) -> None:
    target = read_target(pair.target, TARGET_GSD, 4.0)
    rows, cols = target.gray.shape
    assert (cols, rows) == (750, 688)
    corner = np.array([[cols, rows]], np.float64)
    assert target.to_original(corner).tolist() == [[1200.0, 1100.0]]
