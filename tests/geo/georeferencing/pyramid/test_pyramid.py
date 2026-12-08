"""EPIC-047 Lote 1: the coarse-to-fine pyramid (REQ-MAT-001). Levels from the profile and
the natives, balanced tiles whose cores partition each level, and coordinates and
homographies carried between levels and tiles without loss."""

import copy
import itertools
import json
import random
from pathlib import Path

import jsonschema
import pytest
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg
from dsgeorref_geo.contexts.georeferencing.domain import pyramid as py

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia"
EXAMPLE = CONTRACT / "examples/matching-profile-piramide.example.json"
EXACT = 1e-9


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _pyramid(**change) -> py.Pyramid:
    record = {**_json(EXAMPLE)["pyramid"], **change}
    return py.parse_pyramid(record, "pyramid", 8)


# A photo like the AST-10's (9000 px at ~2.54 m) and a 22 km CBERS window at 2 m.
PHOTO, PHOTO_GSD = (9213, 9180), 2.54
WINDOW_M = (22000.0, 21500.0)
# A homography between the two at the coarse level: rotation, scale and some perspective.
COARSE = 4.0
H = ((0.98, 0.17, 412.3), (-0.16, 0.99, 233.9), (1.1e-6, -7.0e-7, 1.0))


def test_pyramid_tile_coordinate_roundtrip_refinement() -> None:
    """REQ-MAT-001 canonical test: every level, every tile, there and back, exactly."""
    levels = py.plan_levels(COARSE, _pyramid(), (PHOTO_GSD, 2.0))
    assert levels == (4.0, 2.54)  # the finest is the coarser native, never finer
    targets = [py.grid(*PHOTO, PHOTO_GSD, g) for g in levels]
    references = [py.grid(*WINDOW_M, 1.0, g) for g in levels]
    rng = random.Random(47)
    points = [(rng.uniform(0, PHOTO[0]), rng.uniform(0, PHOTO[1])) for _ in range(400)]
    points += [(0.0, 0.0), (float(PHOTO[0]), float(PHOTO[1])), (PHOTO[0] / 2, 0.0)]
    for level, target in zip(levels, targets, strict=True):
        tiles = py.plan_tiles(target.width, target.height, 2048, 64)
        for x, y in points:
            lx, ly = target.to_level(x, y)
            tile = py.owner(tiles, lx, ly)  # exactly one tile owns it
            assert sum(t.owns(lx, ly) for t in tiles) == 1, level
            tx, ty = tile.to_tile(lx, ly)
            back = target.to_original(*tile.to_level(tx, ty))
            assert back == pytest.approx((x, y), abs=EXACT)
    # A homography carried to the finer level and back is the same homography, and maps
    # every point as composing through original pixels and metres would.
    for (ta, ra), (tb, rb) in itertools.pairwise(zip(targets, references, strict=True)):
        fine = py.rescale(H, (ta, tb), (ra, rb))
        again = py.rescale(fine, (tb, ta), (rb, ra))
        assert all(
            again[i][j] == pytest.approx(H[i][j], rel=EXACT, abs=1e-15)
            for i in range(3)
            for j in range(3)
        )
        for x, y in points[:50]:
            via_coarse = rb.to_level(*ra.to_original(*py.apply(H, *ta.to_level(x, y))))
            assert py.apply(fine, *tb.to_level(x, y)) == pytest.approx(via_coarse, abs=1e-6)


def test_levels_follow_the_profile_and_the_data() -> None:
    assert py.plan_levels(4.0, None, (2.54, 2.0)) == (4.0,)  # matching-profile 1.0.0
    assert py.plan_levels(16.0, _pyramid(), (2.54, 2.0)) == (16.0, 8.0, 2.54)  # jumps
    assert py.plan_levels(16.0, _pyramid(max_levels=6), (2.54, 2.0)) == (16.0, 8.0, 4.0, 2.54)
    assert py.plan_levels(2.0, _pyramid(), (2.54, 2.0)) == (2.0,)  # already finer
    assert py.plan_levels(8.0, _pyramid(max_levels=1), (2.54, 2.0)) == (8.0,)
    rescanned = py.plan_levels(4.0, _pyramid(), (1.27, 2.0))  # 1200 dpi: the reference limits
    assert rescanned == (4.0, 2.0)
    with pytest.raises(hg.GeoreferencingError):
        py.plan_levels(4.0, _pyramid(), ())


def test_tiles_are_balanced_and_partition_the_level() -> None:
    tiles = py.plan_tiles(5000, 3001, 2048, 64)
    widths = {t.core[2] - t.core[0] for t in tiles}
    heights = {t.core[3] - t.core[1] for t in tiles}
    assert (
        len(tiles) == 3 * 2 and max(widths) - min(widths) <= 1 and max(heights) - min(heights) <= 1
    )
    assert max(widths) <= 2048 and max(heights) <= 2048  # no thin remainder strip
    covered = sum((t.core[2] - t.core[0]) * (t.core[3] - t.core[1]) for t in tiles)
    assert covered == 5000 * 3001
    for t in tiles:  # the overlap is read, clipped to the level
        x0, y0, x1, y1 = t.window
        assert 0 <= x0 <= t.core[0] and x1 <= 5000 and y0 >= 0 and y1 <= 3001
    assert len(py.plan_tiles(900, 700, 2048, 64)) == 1  # a small level is one tile
    for bad in ((0, 10, 256, 0), (10, 10, 256, 200)):
        with pytest.raises(hg.GeoreferencingError):
            py.plan_tiles(*bad)


def test_the_profile_with_and_without_a_pyramid() -> None:
    schema = _json(CONTRACT / "matching-profile.schema.json")
    old = _json(CONTRACT / "examples/matching-profile.example.json")
    new = _json(EXAMPLE)
    for document in (old, new):
        jsonschema.validate(document, schema)
    assert hg.parse_profile(old).pyramid is None  # 1.0.0 is read as it always was
    profile = hg.parse_profile(new)
    assert profile.pyramid == _pyramid() and profile.pyramid.finest == "native"
    single = {**new, "pyramid": None}
    jsonschema.validate(single, schema)
    assert hg.parse_profile(single).pyramid is None
    for change in (
        lambda d: d.pop("pyramid"),  # 1.1.0 must say it, even as null
        lambda d: d["pyramid"].update(factor=1.0),
        lambda d: d["pyramid"].update(finest="1m"),
        lambda d: d["pyramid"].update(min_inliers=4),  # fewer than estimation needs
        lambda d: d["pyramid"].update(tile_overlap_px=2000),
        lambda d: d["pyramid"].update(extra=1),
    ):
        bad = copy.deepcopy(new)
        change(bad)
        with pytest.raises(hg.GeoreferencingError):
            hg.parse_profile(bad)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**old, "pyramid": None}, schema)  # 1.0.0 has no pyramid
