"""EPIC-112 Lote 1 (ADR-074, REQ-AI-018 in part): the LoFTR runner.

The coarse choice, the tiles, the limits and the pixel convention are proved with small
stand-ins for the three models; the real weights run only where they are
(DSGEOREF_LOFTR_DIR names the folder with the three converted files)."""

import importlib.util
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from dsgeorref_ai.contexts.ai_recovery.adapters.modelpacks.probing import modelpack_probe_file
from dsgeorref_ai.contexts.ai_recovery.adapters.onnx import coarse, loftr
from dsgeorref_ai.contexts.ai_recovery.domain import (
    RunnerSettings,
    parse_manifest,
    parse_registry,
)
from dsgeorref_geo.contexts.georeferencing.domain.homography import ExternalMatcherFailed

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
REGISTRY = ROOT / "infra/ai/matcher-registry.json"
PACK = ROOT / "infra/ai/model-packs/loftr-outdoor-onnx-1.0.0.json"
WEIGHTS = os.environ.get("DSGEOREF_LOFTR_DIR")
CHANNELS = 256


def _signature(gray: Any) -> Any:
    """One unit vector per 8 x 8 cell, the same for cells of the same grey level."""
    levels = np.rint(gray[::8, ::8] * 255).astype(int)
    vectors = np.random.default_rng(7).normal(size=(256, CHANNELS)).astype(np.float32)
    vectors *= 16 / np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors[levels].transpose(2, 0, 1)[None]


class Features:
    def run(self, _: Any, feeds: dict[str, Any]) -> list[Any]:
        gray = feeds["image"][0, 0]
        assert gray.dtype == np.float32 and gray.max() <= 1
        assert gray.shape[0] % 8 == gray.shape[1] % 8 == 0 and max(gray.shape) <= loftr.MAX_SIDE_PX
        rows, cols = gray.shape
        return [_signature(gray), np.zeros((1, 128, rows // 2, cols // 2), np.float32)]


class Tokens:
    def run(self, _: Any, feeds: dict[str, Any]) -> list[Any]:
        maps = (feeds["coarse0"], feeds["coarse1"])
        return [m.reshape(1, CHANNELS, -1).transpose(0, 2, 1) for m in maps]


class Fine:
    def run(self, _: Any, feeds: dict[str, Any]) -> list[Any]:
        assert feeds["windows0"].shape[1:] == (25, 128)
        return [np.full((len(feeds["windows0"]), 2), 0.25, np.float32)]


def _runner(monkeypatch: pytest.MonkeyPatch, budget: int = 4096) -> loftr.Loftr:
    stand_ins = ("1.32.0", [Features(), Tokens(), Fine()])
    monkeypatch.setattr(loftr, "sessions", lambda *_: stand_ins)
    return loftr.Loftr({}, RunnerSettings(max_keypoints=budget), "1.16.0")


def _cells(rows: int, cols: int, seed: int = 1) -> Any:
    """A grey image of 8 x 8 px cells; up to 255 of them have a level of their own."""
    levels = np.random.default_rng(seed).permutation(np.arange(1, 256))
    grid = np.resize(levels, (rows, cols)).astype(np.uint8)
    return np.kron(grid, np.ones((8, 8), np.uint8))


def _full(image: Any) -> Any:
    return np.full(image.shape, 255, np.uint8)


def test_the_pack_is_pinned_promoted_with_the_runner_files() -> None:
    pack = parse_manifest(json.loads(PACK.read_text(encoding="utf-8")))
    registry = parse_registry(json.loads(REGISTRY.read_text(encoding="utf-8")))
    matcher = registry.matcher("loftr")
    assert matcher is not None and matcher.opt_in and matcher.capability == "ia-loftr@1.0.0"
    pin = matcher.pin(pack.pack_id, pack.version)
    assert pin is not None and pin.sha256 == pack.sha256 and pin.status == "promoted"
    assert {f.name for f in pack.files} == {loftr.FEATURES, loftr.COARSE, loftr.FINE}
    assert pack.license_spdx == "Apache-2.0"


def test_the_coarse_choice_is_the_dual_softmax_of_the_whole_matrix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In blocks or at once, the same matches; the textbook formula is the reference."""
    rng = np.random.default_rng(3)
    b = (rng.normal(size=(90, CHANNELS)) * 2).astype(np.float32)
    a = np.concatenate([b[rng.permutation(90)[:50]], b[:20] * 0.2]).astype(np.float32)
    scores = (a @ b.T).astype(np.float64) / CHANNELS / coarse.TEMPERATURE
    rows = np.exp(scores - scores.max(1, keepdims=True))
    cols = np.exp(scores - scores.max(0))
    whole = rows / rows.sum(1, keepdims=True) * cols / cols.sum(0)
    mutual = (whole == whole.max(1, keepdims=True)) & (whole == whole.max(0))
    first, second = np.nonzero(mutual & (whole > coarse.THRESHOLD))
    assert len(first) >= 50
    every = np.ones(len(a), bool), np.ones(len(b), bool)
    for block in (7, 1024):
        monkeypatch.setattr(coarse, "BLOCK", block)
        found = coarse.mutual_best(a, b, every)
        assert found.first.tolist() == first.tolist() and found.second.tolist() == second.tolist()
        assert np.allclose(found.score, whole[first, second], atol=1e-5)
    none = coarse.mutual_best(a, b, (every[0], ~every[1]))
    assert len(none.first) == 0


def test_matches_come_in_the_centre_convention(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same image moved by two cells: every point 16 px apart plus the fine offset (0.25
    of half a window of 4 px), pixel centres at whole numbers, none near an edge."""
    scene = _cells(15, 17)
    first, second = scene[:, 16:], scene[:, :-16]
    a, b, seen, cells = _runner(monkeypatch).match(first, _full(first), second, _full(second))
    assert len(a) == (15 - 4) * (15 - 4 - 2) and seen == cells == 15 * 15
    assert np.allclose(b - a, [16 + 1, 1]) and np.allclose((a + 0.5) % 8, 0)
    assert a.min() >= 16 - 0.5 and a.max() <= 12 * 8 - 0.5


def test_nothing_is_matched_off_a_mask_and_the_budget_holds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = _cells(15, 15)
    half = _full(scene)
    half[:, 64:] = 0
    a, _, seen, _ = _runner(monkeypatch).match(scene, half, scene, _full(scene))
    assert len(a) > 0 and a[:, 0].max() < 64 and seen == 15 * 8
    a, _, _, _ = _runner(monkeypatch, 64).match(scene, _full(scene), scene, _full(scene))
    assert len(a) == 64
    nothing = np.zeros_like(scene)
    a, b, seen, _ = _runner(monkeypatch).match(scene, nothing, scene, _full(scene))
    assert len(a) == len(b) == seen == 0


def test_a_large_reference_is_cut_in_tiles(monkeypatch: pytest.MonkeyPatch) -> None:
    """The photo's ground lies across the first tiles' edge: one overlapping tile holds it
    whole, and no target cell is matched twice."""
    assert loftr.tile_starts(832) == [0] and loftr.tile_starts(833) == [0, 8]
    assert loftr.tile_starts(1300) == [0, 472] and loftr.tile_starts(1664) == [0, 480, 832]
    photo = _cells(15, 15)
    reference = np.zeros((840, 1304), np.uint8)
    reference[400:520, 760:880] = photo
    valid = (reference > 0).astype(np.uint8)
    a, b, _, cells = _runner(monkeypatch).match(photo, _full(photo), reference, valid)
    assert len(a) >= 11 * 11 and len(np.unique(a, axis=0)) == len(a) and cells == 15 * 15
    assert np.allclose(b - a, [760 + 1, 400 + 1])


def test_a_photo_past_the_limit_and_a_runtime_failure_are_that_pairs_problem(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _runner(monkeypatch)
    big = np.ones((840, 100), np.uint8)
    with pytest.raises(ExternalMatcherFailed, match="aceita até 832: use um GSD"):
        runner.match(big, big, big, big)

    class Broken:
        def run(self, *_: Any) -> Any:
            raise MemoryError("sem memória")

    runner._features = Broken()
    small = _cells(6, 6)
    with pytest.raises(ExternalMatcherFailed, match="falhou neste par: sem memória"):
        runner.match(small, _full(small), small, _full(small))


@pytest.mark.skipif(not WEIGHTS, reason="sem DSGEOREF_LOFTR_DIR: os pesos não ficam no repositório")
def test_the_official_pack_runs_the_same_way_twice() -> None:
    pytest.importorskip("onnxruntime")
    report, code = modelpack_probe_file(PACK, Path(str(WEIGHTS)), REGISTRY)
    assert code == 0 and report["repeatable"] and report["matches"] >= 50
    assert report["corner_error_px"] <= 2.0


def test_an_image_described_alone_matches_as_in_the_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    """EPIC-112 Lote 3: the national triage keeps the coarse map of each sheet. Without the
    fine step the matches are the same cells, each at its corner."""
    runner = _runner(monkeypatch)
    image = _cells(12, 12)
    a, b, _, _ = runner.match(image, _full(image), image, _full(image))
    one = runner.describe(image, _full(image))
    assert one["coarse"].dtype == np.float16 and one["cells"].shape == (12, 12)
    c, d = runner.match_described(one, one)
    assert np.array_equal(a, c) and np.array_equal(c, d)
    assert np.abs(b - d).max() <= 8
    large = np.zeros((900, 40), np.uint8)
    with pytest.raises(ExternalMatcherFailed, match="832"):
        runner.describe(large, large)


class Card:
    """The arithmetic of the two graphs, for where the runtime is not installed."""

    def __init__(self, share: bool) -> None:
        self.share, self.sizes = share, set()  # type: ignore[var-annotated]

    def run(self, _: Any, feeds: dict[str, Any]) -> list[Any]:
        self.sizes.add((feeds["a"].shape, feeds["b"].shape))
        scores = feeds["a"] @ feeds["b"].T * feeds["scale"] + feeds["rows"] + feeds["cols"]
        if not self.share:
            return [np.logaddexp.reduce(scores, axis=0, keepdims=True)]
        rows = np.logaddexp.reduce(scores, axis=1, keepdims=True)
        share = np.exp(2 * scores - rows - feeds["total"])
        return [share.argmax(1), share.max(1), share.max(0)]


def test_the_video_card_chooses_the_same_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coarse, "CARD_BLOCK", 128)
    monkeypatch.setattr(coarse, "CARD_CELLS", 320)
    rng = np.random.default_rng(3)
    a = rng.normal(size=(300, CHANNELS)).astype(np.float32)
    b = (a[rng.permutation(300)][:280] + rng.normal(size=(280, CHANNELS)) * 0.3).astype(np.float32)
    allowed = rng.random(300) > 0.1, rng.random(280) > 0.1
    here = coarse.mutual_best(a, b, allowed)
    assert len(here.first) > 100
    stand_in = [Card(False), Card(True)]
    cards: list[Any] = [stand_in]
    if importlib.util.find_spec("onnxruntime"):
        ort = importlib.import_module("onnxruntime")
        cpu = ["CPUExecutionProvider"]
        cards.append([ort.InferenceSession(g.read_bytes(), providers=cpu) for g in coarse.GRAPHS])
    for card in cards:
        there = coarse.mutual_best_on_card(card, a, b, allowed)
        assert np.array_equal(here.first, there.first)
        assert np.array_equal(here.second, there.second)
        assert np.allclose(here.score, there.score, atol=1e-4)
    # one size only, whatever the images: the card's memory does not grow
    assert all(c.sizes == {((128, CHANNELS), (320, CHANNELS))} for c in stand_in)
