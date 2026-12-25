"""The delivered photos against their neighbours (EPIC-112 Lote 3, ADR-074): no ground truth.

A synthetic ground is cut into overlapping georeferenced photos; one of them is delivered out
of place in its first attempt and in place in the second."""

import io
import json
from pathlib import Path
from typing import Any

import cv2
import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import cascade
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.cascade import (
    Attempt,
    parse_cascade,
)
from dsgeorref_geo.contexts.relative_mosaic.adapters.confirming_command import confirm_file
from dsgeorref_geo.contexts.relative_mosaic.adapters.neighbour_command import neighbour_file
from dsgeorref_geo.contexts.relative_mosaic.adapters.neighbouring import Comparer
from dsgeorref_geo.contexts.relative_mosaic.domain import neighbours as nb
from dsgeorref_geo.contexts.relative_mosaic.domain.profile import MosaicError
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts/contexts/relative_mosaic/geo/mosaico-relativo"
OFFICIAL = ROOT / "infra/mosaic-profiles/vizinhas-0.1.0.json"
SIDE, STEP, GSD = 700, 420, 10.0
WEST, NORTH = 700000.0, 8100000.0
NAMES = ("a", "b", "c", "d")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _ground() -> np.ndarray:
    rng = np.random.default_rng(7)
    size = (SIDE, 3 * STEP + SIDE)
    image = np.zeros(size, np.float64)
    for sigma, weight in ((1.5, 0.4), (4.0, 0.8), (12.0, 1.0)):
        image += weight * cv2.GaussianBlur(rng.normal(0, 1, size), (0, 0), sigma) * sigma
    image = (image - image.min()) / (image.max() - image.min()) * 230 + 20
    return np.asarray(image, np.uint8)


def _write(folder: Path, name: str, image: np.ndarray, west: float) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"foto-{name}_georref_epsg_31982.tif"
    profile = {"driver": "GTiff", "width": SIDE, "height": SIDE, "count": 1, "dtype": "uint8"}
    profile |= {"crs": "EPSG:31982", "transform": from_origin(west, NORTH, GSD, GSD), "nodata": 0}
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(image[None])
    return path


@pytest.fixture(scope="module")
def deliveries(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """`rodada-0`: the four photos, `c` 300 m to the east; `rodada-1`: only `c`, in place."""
    root, ground = tmp_path_factory.mktemp("entrega"), _ground()
    for k, name in enumerate(NAMES):
        image, west = ground[:, k * STEP : k * STEP + SIDE], WEST + k * STEP * GSD
        _write(root / "rodada-0", name, image, west + (300.0 if name == "c" else 0.0))
        if name == "c":
            _write(root / "rodada-1", name, image, west)
    return {n: root / n for n in ("rodada-0", "rodada-1")}


@pytest.fixture
def judged(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Every pair accepted; the misplaced attempt has the smaller transfer error, so the
    cascade's own rule (D17) prefers it. The manifest only gives the photos' file names."""
    manifest = tmp_path / "manifesto.json"
    assets = [{"asset_id": n, "path": f"fotos/foto-{n}.tif"} for n in NAMES]
    manifest.write_text(json.dumps({"assets": assets}), encoding="utf-8")

    def attempts(_: Path, verdicts: Path, number: int) -> dict[str, list[Attempt]]:
        first = verdicts.name == "v0"
        source, p50 = ("cbers4a-wpm-pan", 20.0) if first else ("landsat-tm", 30.0)
        return {
            n: [Attempt(number, source, f"{n}-{source}", "accepted", p50)]
            for n in (NAMES if first else ("c",))
        }

    monkeypatch.setattr(cascade, "attempts_of", attempts)
    return manifest


def _given(manifest: Path, deliveries: dict[str, Path], *names: str) -> list[list[str]]:
    return [[n, str(manifest), f"v{n[-1]}", str(deliveries[n])] for n in names]


def _request(tmp_path: Path, photos: tuple[str, ...] = NAMES) -> Path:
    area = {"kind": "bbox", "bounds": [-49.2, -17.4, -49.0, -17.2]}
    rows = [
        {"photo_id": n, "area": area, "uncertainty_m": 0.0, "exclude_sources": ["cbers4a-wpm-pan"]}
        for n in photos
    ]
    request = {"schema_version": "1.0.0", "lot_id": "lote", "epoch": [1960, 1969], "photos": rows}
    path = tmp_path / "pedido.json"
    path.write_text(json.dumps(request), encoding="utf-8")
    return path


def test_the_misplaced_photo_changes_to_the_attempt_that_agrees(
    judged: Path, deliveries: dict[str, Path], tmp_path: Path
) -> None:
    out, again = tmp_path / "vizinhas.json", tmp_path / "proximo.json"
    options = {"profile": str(OFFICIAL), "out": str(out), "next": str(again)}
    options["request"] = str(_request(tmp_path))
    report, code = neighbour_file(_given(judged, deliveries, "rodada-0", "rodada-1"), options)
    assert code == 0, report
    document = _load(out)
    jsonschema.validate(document, _load(CONTRACT / "neighbour-check.schema.json"))
    photos = {p["photo_id"]: p for p in document["photos"]}
    assert photos["c"]["attempt"] == "rodada-1" and photos["c"]["changed_from"] == "rodada-0"
    assert photos["c"]["source_id"] == "landsat-tm" and photos["c"]["status"] == "agrees"
    assert all(photos[n]["changed_from"] is None for n in ("a", "b", "d"))
    assert document["summary"]["changed"] == 1 and document["summary"]["worst_pair_m"] < 5
    assert [(p["a"], p["b"]) for p in document["pairs"]] == [("a", "b"), ("b", "c"), ("c", "d")]
    assert report["again"] == [] and not again.exists()


def test_without_another_attempt_it_is_named_and_goes_back_to_the_sources(
    judged: Path, deliveries: dict[str, Path], tmp_path: Path
) -> None:
    """Accepted by the SGV and still sent on: the request excludes what it was tried with."""
    out, again = tmp_path / "vizinhas.json", tmp_path / "proximo.json"
    options = {"profile": str(OFFICIAL), "out": str(out), "next": str(again)}
    options["request"] = str(_request(tmp_path))
    given = _given(judged, deliveries, "rodada-0")
    report, code = neighbour_file(given, options)
    assert code == 3 and "c" in report["disagreeing"], report
    photos = {p["photo_id"]: p for p in _load(out)["photos"]}
    assert photos["c"]["mismatch_m"] == pytest.approx(300, abs=5)
    assert photos["a"]["status"] == "agrees"
    asked = {p["photo_id"]: p for p in _load(again)["photos"]}
    assert asked["c"]["exclude_sources"] == ["cbers4a-wpm-pan"]
    assert set(asked) == set(report["disagreeing"]) == set(report["again"])
    for wrong in ({"out": str(out)}, {"out": str(tmp_path / "x"), "request": None}):
        report, code = neighbour_file(given, options | wrong)
        assert code == 1 and not report["ok"]
    assert neighbour_file([*given, *given], options | {"out": str(tmp_path / "y")})[1] == 1


def test_ops_neighbour_check(judged: Path, deliveries: dict[str, Path], tmp_path: Path) -> None:
    args = ["ops", "neighbour-check", "--profile", str(OFFICIAL), "--out", str(tmp_path / "v")]
    for given in _given(judged, deliveries, "rodada-0", "rodada-1"):
        args += ["--attempt", *given]
    out = io.StringIO()
    assert cli.main(args, env={}, out=out) == 0
    assert json.loads(out.getvalue())["summary"]["changed"] == 1


def test_a_reviewable_photo_enters_a_delivery_only_beside_its_neighbours(
    judged: Path, deliveries: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`a` and `b` are delivered; `c` has a proposal 300 m off and one in place, and `d`, that
    only touches `c`, is confirmed by it."""
    final = tmp_path / "final"
    ground = _ground()
    for k, name in enumerate(("a", "b")):
        _write(final, name, ground[:, k * STEP : k * STEP + SIDE], WEST + k * STEP * GSD)
    assets = [{"asset_id": n, "path": f"fotos/foto-{n}.tif"} for n in (*NAMES, "z")]
    judged.write_text(json.dumps({"assets": assets}), encoding="utf-8")
    proposals = tmp_path / "plana"
    _write(proposals, "d", ground[:, 3 * STEP : 3 * STEP + SIDE], WEST + 3 * STEP * GSD)
    _write(proposals, "z", ground[:, :SIDE], WEST + 500_000)

    def attempts(_: Path, verdicts: Path, number: int) -> dict[str, list[Attempt]]:
        names = {"v0": ("a", "b", "c"), "v1": ("c",), "va": ("d", "z")}[verdicts.name]
        return {n: [Attempt(number, "tm", f"{n}-{number}", "reviewable", 30.0)] for n in names}

    monkeypatch.setattr(cascade, "attempts_of", attempts)
    row = {"source_id": "tm", "verdict": "accepted", "changed_from": None}
    photos = [{"photo_id": n, "attempt": "r", "pair_id": n, **row} for n in ("a", "b")]
    photos[1]["changed_from"] = "antes"
    check, out = tmp_path / "vizinhas-1.json", tmp_path / "vizinhas-2.json"
    check.write_text(json.dumps({"photos": photos}), encoding="utf-8")
    given = [*_given(judged, deliveries, "rodada-0", "rodada-1"),
             ["plana", str(judged), "va", str(proposals)]]  # fmt: skip
    args = ["ops", "neighbour-confirm", "--check", str(check), "--final", str(final)]
    args += ["--profile", str(OFFICIAL), "--out", str(out)]
    for one in given:
        args += ["--attempt", *one]
    told = io.StringIO()
    assert cli.main(args, env={}, out=told) == 0
    report = json.loads(told.getvalue())
    assert {p: r["attempt"] for p, r in report["confirmed"].items()} == {
        "c": "rodada-1", "d": "plana"}  # fmt: skip
    assert report["left_out"] == {"z": None}  # far from all: no proof
    document = _load(out)
    jsonschema.validate(document, _load(CONTRACT / "neighbour-check.schema.json"))
    rows = {p["photo_id"]: p for p in document["photos"]}
    assert set(rows) == {"a", "b", "c", "d"} and rows["b"]["changed_from"] == "antes"
    assert rows["c"]["verdict"] == "reviewable" and rows["c"]["status"] == "agrees"
    options = {"check": check, "final": final, "profile": OFFICIAL, "out": tmp_path / "x"}
    report, code = confirm_file(given[:1], options)  # only the one 300 m off
    assert code == 3 and report["left_out"]["c"] == pytest.approx(300, abs=5)
    assert not (tmp_path / "x").exists()
    assert confirm_file(given[:1], options | {"final": tmp_path})[1] == 1


def test_a_file_far_away_is_not_a_neighbour(deliveries: dict[str, Path], tmp_path: Path) -> None:
    profile = nb.parse_neighbour_profile(_load(OFFICIAL))
    a, b, far = (nb.Delivered(n, "r", "s", n, "accepted", 0) for n in ("a", "b", "longe"))
    source = deliveries["rodada-0"] / "foto-b_georref_epsg_31982.tif"
    with rasterio.open(source) as src:
        image, centre = src.read(1), src.xy(SIDE // 2, SIDE // 2)
    away = _write(tmp_path, "longe", image, centre[0] + 200_000)
    first = deliveries["rodada-0"] / "foto-a_georref_epsg_31982.tif"
    compare = Comparer({a: first, b: source, far: away}, profile)
    found = compare(a, b)
    assert found is not None and found.median_m < 5 and compare(b, a) is found
    assert compare(b, far) is None  # the same image, 200 km away: not a neighbour


def _item(photo: str, attempt: str, rank: int = 0) -> nb.Delivered:
    return nb.Delivered(photo, attempt, "s", f"{photo}-{attempt}", "accepted", rank)


def test_the_printed_frame_does_not_make_two_photos_neighbours(tmp_path: Path) -> None:
    """The marks around the photo are the same in every photo of the roll: two photos that do
    not overlap matched by them, kilometres apart."""
    rng = np.random.default_rng(3)
    frame, paths = np.asarray(rng.integers(20, 250, (SIDE, SIDE)), np.uint8), []
    frame = cv2.GaussianBlur(frame, (0, 0), 1.5)
    for k in range(2):
        image = cv2.GaussianBlur(
            np.asarray(rng.integers(20, 250, (SIDE, SIDE)), np.uint8), (0, 0), 3
        )
        image[:26], image[-26:], image[:, :26], image[:, -26:] = (
            frame[:26], frame[-26:], frame[:, :26], frame[:, -26:]
        )  # fmt: skip
        paths.append(_write(tmp_path / str(k), "x", image, WEST + k * SIDE * GSD))
    document = _load(OFFICIAL)
    a, b = (nb.Delivered(n, "r", "s", n, "accepted", 0) for n in ("a", "b"))
    files = dict(zip((a, b), paths, strict=True))
    whole = nb.parse_neighbour_profile(document | {"frame_margin_ratio": 0.0})
    found = Comparer(files, whole)(a, b)
    assert found is not None and found.median_m > 6000
    assert Comparer(files, nb.parse_neighbour_profile(document))(a, b) is None


def test_a_worse_verdict_or_a_small_gain_never_takes_the_place() -> None:
    profile = nb.parse_neighbour_profile(_load(OFFICIAL))
    start = {p: _item(p, "0") for p in ("a", "b", "c")}

    def run(option: nb.Delivered, far: float) -> dict[str, nb.Delivered]:
        def compare(x: nb.Delivered, y: nb.Delivered) -> nb.Mismatch | None:
            if "c" not in (x.photo_id, y.photo_id):
                return nb.Mismatch(100, 10.0, 20.0)
            other = far if option in (x, y) else 200.0
            return nb.Mismatch(100, other, other)

        options = {p: [i] for p, i in start.items()} | {"c": [start["c"], option]}
        return nb.resolve(options, start, compare, profile)

    assert run(_item("c", "1"), 20.0)["c"].attempt == "1"
    assert run(_item("c", "1", rank=1), 20.0)["c"].attempt == "0"  # reviewable: never
    assert run(_item("c", "1"), 190.0)["c"].attempt == "0"  # 5% better is not enough


def test_the_profile_contract() -> None:
    document = _load(OFFICIAL)
    jsonschema.validate(document, _load(CONTRACT / "neighbour-profile.schema.json"))
    for change in ({"features": 6000.5}, {"ratio": 2}, {"schema_version": "9"}, {"outra": 1}):
        with pytest.raises(MosaicError):
            nb.parse_neighbour_profile(document | change)


def test_the_cascade_benchmark_follows_from_its_photos_and_pairs() -> None:
    """The Owner's second cascade (14 of 14), and the neighbours before and after the camera
    with affinity: the summaries follow from the photos and the pairs recorded."""
    document = _load(ROOT / "infra/benchmarks/lots/benchmark-epic-112-cascata.json")
    summary = parse_cascade(document["cascade"]["document"])["summary"]
    assert summary["accepted"] == summary["photos"] == 14
    limit = _load(OFFICIAL)["max_mismatch_m"]
    runs = document["neighbours"]
    for run in runs.values():
        medians = [p["median_m"] for p in run["pairs"]]
        assert run["summary"]["median_m"] == pytest.approx(np.median(medians), abs=0.06)
        assert run["summary"]["worst_pair_m"] == max(medians)
        for photo in run["photos"]:
            name = photo["photo_id"]
            beside = [p["p95_m"] for p in run["pairs"] if name in (p["a"], p["b"])]
            assert photo["mismatch_m"] == pytest.approx(np.median(beside), abs=0.11)
            assert (photo["status"] == "disagrees") == (photo["mismatch_m"] > limit)
    bent = "ast10-60k-r-39-5536"
    assert [p["photo_id"] for p in runs["before"]["photos"] if p["status"] == "disagrees"] == [bent]
    assert [p["photo_id"] for p in runs["swap"]["photos"] if p["changed_from"]] == [bent]
    assert runs["after"]["summary"]["median_m"] < runs["before"]["summary"]["median_m"]
    # the third cascade: no area given by anyone, every photo accepted and in agreement
    blind = parse_cascade(document["blind_cascade"]["document"])["summary"]
    assert blind["accepted"] == blind["photos"] == runs["blind"]["summary"]["agrees"] == 14
    assert runs["blind"]["summary"]["worst_pair_m"] < runs["before"]["summary"]["median_m"]
    for fit in document["camera"]["fits"]:  # the same roll, the same scan
        low, high = (-0.015, -0.010) if "r-39" in fit["pair_id"] else (-0.004, 0.0)
        assert low < fit["aspect"] < high
