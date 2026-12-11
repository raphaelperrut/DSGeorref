"""EPIC-050 Lote 4: DISK in tiles (memory bounded whatever the reference window), the
keypoint budget spread by the mask, and a runtime failure as the pair's own problem."""

import numpy as np
import pytest
from dsgeorref_ai.contexts.ai_recovery.adapters.onnx import disk_lightglue, tiling
from dsgeorref_ai.contexts.ai_recovery.domain import RunnerSettings
from dsgeorref_geo.contexts.georeferencing.domain.homography import ExternalMatcherFailed


class Grid:
    """A fake DISK: a keypoint every 10 pixels of the tile, scored by a fixed field of the
    whole image (so the same pixel has the same score in any tile), descriptor = position."""

    def __init__(self, field: np.ndarray):
        self.field, self.shapes = field, []

    def __call__(self, image: np.ndarray):
        _, _, rows, cols = image.shape
        self.shapes.append((rows, cols))
        ys, xs = np.mgrid[5:rows:10, 5:cols:10]
        xy = np.c_[xs.ravel(), ys.ravel()].astype(np.int64)
        # the tile does not know its origin: score by its pixel values instead
        score = image[0, 0, xy[:, 1], xy[:, 0]].astype(np.float32)
        desc = np.repeat(score[:, None], 128, axis=1)
        return xy, score, desc


def _image(rows: int, cols: int) -> np.ndarray:
    return np.random.default_rng(7).integers(1, 255, (rows, cols), dtype=np.uint8)


def test_one_tile_is_the_whole_image_as_before() -> None:
    gray = _image(300, 400)
    mask = np.full(gray.shape, 255, np.uint8)
    fake = Grid(gray)
    xy, _desc = tiling.tiled_features(gray, mask, fake, 50)
    assert fake.shapes == [(304, 400)]  # padded to DISK's stride, read once
    scores = gray[xy[:, 1].astype(int), xy[:, 0].astype(int)]
    assert len(xy) == 50 and list(scores) == sorted(scores, reverse=True)


def test_large_images_are_read_in_bounded_tiles() -> None:
    gray = _image(2000, 1500)
    mask = np.full(gray.shape, 255, np.uint8)
    fake = Grid(gray)
    xy, desc = tiling.tiled_features(gray, mask, fake, 600)
    assert len(fake.shapes) > 1
    assert max(max(s) for s in fake.shapes) <= tiling.TILE + tiling.STRIDE
    assert len(xy) == 600 and len({tuple(p) for p in xy.tolist()}) == 600  # no duplicates
    assert desc.shape == (600, 128)
    # spread: every quarter of the image gets its share of the budget
    for rows in (slice(0, 1000), slice(1000, 2000)):
        for cols in (slice(0, 750), slice(750, 1500)):
            inside = (
                (xy[:, 1] >= rows.start) & (xy[:, 1] < rows.stop)
                & (xy[:, 0] >= cols.start) & (xy[:, 0] < cols.stop)
            )  # fmt: skip
            assert 100 <= inside.sum() <= 200


def test_only_inside_the_mask_and_budget_follows_it() -> None:
    gray = _image(1600, 1600)
    mask = np.zeros(gray.shape, np.uint8)
    mask[:, :400] = 255  # only the left quarter is terrain
    xy, _ = tiling.tiled_features(gray, mask, Grid(gray), 300)
    assert len(xy) == 300 and (xy[:, 0] < 400).all()
    empty = tiling.tiled_features(gray, np.zeros_like(mask), Grid(gray), 300)
    assert empty[0].shape == (0, 2) and empty[1].shape == (0, 128)


def test_quotas_add_up_to_the_budget() -> None:
    assert sum(tiling._quotas([1, 1, 1], 100)) == 100
    assert tiling._quotas([3, 0, 1], 8) == [6, 0, 2]


def test_a_runtime_failure_is_the_pair_s_problem() -> None:
    runner = disk_lightglue.DiskLightGlue.__new__(disk_lightglue.DiskLightGlue)
    runner.settings = RunnerSettings()

    class OutOfMemory:
        def run(self, *_args):
            raise MemoryError("bad allocation")

    runner._extractor = OutOfMemory()
    gray, mask = _image(100, 100), np.full((100, 100), 255, np.uint8)
    with pytest.raises(ExternalMatcherFailed, match="bad allocation"):
        runner.match(gray, mask, gray, mask)
