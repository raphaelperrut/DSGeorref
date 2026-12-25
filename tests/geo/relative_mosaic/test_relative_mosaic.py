"""The relative mosaic (EPIC-098 Lote 1, ADR-073, REQ-MOS-001, REQ-MOS-003, REQ-MOS-006).

A synthetic scene is cut into overlapping "photos" (two strips of three, each photo a little
rotated, as aerial photos are); a seventh photo comes from another scene and overlaps none.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import cv2
import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.relative_mosaic.adapters.command import relative_mosaic_file
from dsgeorref_geo.contexts.relative_mosaic.domain.graph import Edge, components, strong
from dsgeorref_geo.contexts.relative_mosaic.domain.profile import MosaicError, parse_profile
from dsgeorref_geo.contexts.relative_mosaic.domain.quality import folded, judge

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts/contexts/relative_mosaic/geo/mosaico-relativo"
OFFICIAL = ROOT / "infra/mosaic-profiles/mosaico-relativo-0.2.0.json"
SIDE = 700
STEP = 420  # 40% overlap along and across the strips


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _scene(seed: int, size: tuple[int, int]) -> np.ndarray:
    rng = np.random.default_rng(seed)
    image = np.zeros(size, np.float64)
    for sigma, weight in ((1.5, 0.4), (4.0, 0.8), (12.0, 1.0)):
        noise = rng.normal(0, 1, size)
        image += weight * cv2.GaussianBlur(noise, (0, 0), sigma) * sigma
    image = (image - image.min()) / (image.max() - image.min()) * 230 + 20
    return np.asarray(image, np.uint8)


def _photo(scene: np.ndarray, x: int, y: int, angle: float) -> np.ndarray:
    centre = (x + SIDE / 2, y + SIDE / 2)
    matrix = cv2.getRotationMatrix2D(centre, angle, 1.0)
    matrix[:, 2] -= (x, y)
    return cv2.warpAffine(scene, matrix, (SIDE, SIDE), flags=cv2.INTER_LINEAR)


@pytest.fixture(scope="module")
def photos(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("fotos")
    scene = _scene(7, (STEP + SIDE + 200, 2 * STEP + SIDE + 200))
    angles = iter([0.0, 1.5, -1.0, 2.0, -0.5, 1.0])
    for row in range(2):
        for col in range(3):
            image = _photo(scene, 100 + col * STEP, 100 + row * STEP, next(angles))
            cv2.imwrite(str(folder / f"faixa{row + 1}-{col + 1}.png"), image)
    cv2.imwrite(str(folder / "sozinha.png"), _scene(99, (SIDE, SIDE)))
    return folder


def _profile(tmp: Path, **change: Any) -> Path:
    document = {**_json(OFFICIAL), "work_scale": 1, "features": 3000, "tile_px": 256, **change}
    path = tmp / "perfil.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _run(photos: Path, tmp: Path, **change: Any) -> tuple[dict[str, Any], int, Path]:
    out = tmp / "mosaico"
    report, code = relative_mosaic_file(
        [photos], {"profile": _profile(tmp, **change), "out": out, "dense": True}
    )
    return report, code, out


@pytest.fixture(scope="module")
def built(photos: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, Any], Path]:
    tmp = tmp_path_factory.mktemp("rodada")
    report, code, out = _run(photos, tmp)
    assert code == 0, report
    return _json(out / "mosaico-relativo.json"), out


def test_relative_mosaic_is_optional_post_batch_and_non_blocking(
    photos: Path, built: tuple[dict[str, Any], Path], tmp_path: Path
) -> None:
    """REQ-MOS-001 canonical test: the relative mosaic is an optional step after the lot; it
    only reads the photos (published results stay byte for byte), and a photo it cannot use
    is left out with its reason while the others are mosaicked."""
    document, out = built
    jsonschema.validate(document, _json(CONTRACT / "relative-mosaic.schema.json"))
    assert document["left_out"] == [
        {"photo": "sozinha", "reason": "nenhuma sobreposição com evidência suficiente"}
    ]
    (mosaic,) = document["mosaics"]
    assert mosaic["state"] == "built" and len(mosaic["photos"]) == 6
    shas = {p["name"]: p["sha256"] for p in document["photos"]}
    for path in sorted(photos.iterdir()):  # the inputs are untouched
        assert hashlib.sha256(path.read_bytes()).hexdigest() == shas[path.stem]
    # published elsewhere: never touched, and --out must be new or empty
    published = tmp_path / "publicado.tif"
    published.write_bytes(b"resultado publicado")
    before = published.read_bytes()
    report, code = relative_mosaic_file([photos], {"profile": _profile(tmp_path), "out": out})
    assert code == 1 and "nova ou vazia" in report["problems"][0]
    assert published.read_bytes() == before
    assert (
        relative_mosaic_file(
            [photos / "sozinha.png"], {"profile": OFFICIAL, "out": tmp_path / "x"}
        )[1]
        == 1
    )


def test_global_relative_alignment_cycle_drift_foldover_and_weak_bridge_split(
    photos: Path, built: tuple[dict[str, Any], Path], tmp_path: Path
) -> None:
    """REQ-MOS-003 canonical test: the geometry comes from the original pairwise evidence and
    a global optimisation; cycles close (every overlap's residual small), drift and foldover
    are refused, and a weak bridge splits the graph instead of holding it together."""
    document, _ = built
    (mosaic,) = document["mosaics"]
    quality = mosaic["quality"]
    assert len(quality["edges"]) >= 7  # a 2 x 3 block has cycles, not only a tree
    assert quality["residual_max_px"] < 3.0 and quality["folded"] == [] and quality["passes"]
    # the pairwise evidence is the pairs' own inliers
    assert {(e["a"], e["b"]) for e in quality["edges"]} <= {
        (p["a"], p["b"]) for p in document["pairs"]
    }
    # drift: one photo pushed 20 px off its overlaps is refused by the residuals
    eye = np.eye(3)
    edge = Edge("a", "b", 200, eye)
    pushed = {"a": eye, "b": np.array([[1, 0, 20.0], [0, 1, 0], [0, 0, 1]])}
    verdict = judge([edge], pushed, {"a": (700.0, 700.0), "b": (700.0, 700.0)}, 5.0)
    assert not verdict["passes"] and verdict["residual_max_px"] == pytest.approx(20.0)
    # foldover: a mirrored photo folds over itself
    assert folded(np.diag([-1.0, 1.0, 1.0]), (700.0, 700.0)) and not folded(eye, (700.0, 700.0))
    # weak bridge: two triangles held by one thin overlap are split into two mosaics
    tri = [
        Edge("a", "b", 300, eye),
        Edge("b", "c", 300, eye),
        Edge("a", "c", 300, eye),
        Edge("d", "e", 300, eye),
        Edge("e", "f", 300, eye),
        Edge("d", "f", 300, eye),
    ]
    thin = Edge("c", "d", 70, eye)
    names = list("abcdef")
    assert len(components(names, [*tri, thin])) == 1
    assert len(components(names, strong([*tri, thin], names, 100))) == 2
    assert len(components(names, strong([*tri, Edge("c", "d", 150, eye)], names, 100))) == 1
    # a component that fails its residuals is refused, the run still says why
    report, code, _ = _run(photos, tmp_path, max_edge_residual_px=0.01)
    assert code == 3 and report["mosaics"][0]["state"] == "refused"
    assert "resíduo" in report["mosaics"][0]["reason"]


def test_overlap_source_stack_seamline_analytical_preview_blend_and_provenance(
    photos: Path, built: tuple[dict[str, Any], Path]
) -> None:
    """REQ-MOS-006 canonical test: overlaps keep the stack of sources; seams pick one source
    per pixel for the analytical mosaic (no blending: every pixel comes from one photo); a
    blended look is only the preview; provenance is per tile, and per pixel on demand."""
    document, out = built
    (mosaic,) = document["mosaics"]
    folder = out / mosaic["id"]
    with rasterio.open(folder / "mosaico.tif") as src:
        image = src.read(1)
        assert src.crs is None and src.nodata == 0  # relative: no georeference
        assert src.overviews(1)
    with rasterio.open(folder / "fontes.tif") as src:
        sources = src.read(1)
    valid = image > 0
    names = mosaic["photos"]
    assert set(np.unique(sources[valid])) <= set(range(len(names)))
    assert np.all(sources[~valid] == 65535)
    # per tile: the stack has every photo that covers it, the chosen pixels add up
    tiles = mosaic["tiles"]
    assert any(len(t["stack"]) >= 3 for t in tiles)  # overlaps keep their sources
    assert all(set(t["chosen"]) <= set(t["stack"]) for t in tiles)
    total = sum(sum(t["chosen"].values()) for t in tiles)
    assert total == int(valid.sum()) == sum(mosaic["chosen_pixels"].values())
    # no blending: each pixel equals its photo resampled there (to 1 grey level)
    names_index = {n: i for i, n in enumerate(names)}
    shift_ok = 0
    for name in names:
        photo = cv2.imread(str(photos / f"{name}.png"), cv2.IMREAD_GRAYSCALE)
        matrix = np.linalg.inv(np.asarray(mosaic["to_mosaic"][name]))
        ys, xs = np.nonzero(sources == names_index[name])
        pick = np.linspace(0, len(xs) - 1, 200).astype(int)
        pts = np.c_[xs[pick], ys[pick], np.ones(len(pick))].T
        back = matrix @ pts
        u, v = back[0] / back[2], back[1] / back[2]
        sampled = cv2.remap(
            photo, u.astype(np.float32)[None], v.astype(np.float32)[None], cv2.INTER_LINEAR
        )[0]
        shift_ok += int(np.sum(np.abs(sampled.astype(int) - image[ys[pick], xs[pick]]) <= 1))
    assert shift_ok >= 0.98 * 200 * len(names)
    assert (folder / "previa.jpg").is_file()


def test_the_profile_fails_closed() -> None:
    official = _json(OFFICIAL)
    jsonschema.validate(official, _json(CONTRACT / "relative-mosaic-profile.schema.json"))
    assert parse_profile(official).work_scale == 4
    for change in (
        {"work_scale": 0},
        {"ratio": 1.2},
        {"features": 10.5},
        {"tile_px": True},
        {"schema_version": "0.9.0"},
        {"extra": 1},
    ):
        with pytest.raises(MosaicError):
            parse_profile({**official, **change})


# --- EPIC-098 Lote 2: out of core, on demand, hierarchical provenance, leave-one-out ---


def _render(built: tuple[dict[str, Any], Path], out: Path, **options: Any) -> tuple[Any, int]:
    from dsgeorref_geo.contexts.relative_mosaic.adapters.render_command import render_file

    return render_file(built[1], {"out": out, **options})


def _read(path: Path) -> np.ndarray:
    with rasterio.open(path) as src:
        return src.read(1)


def test_out_of_core_pair_tile_rendering_ram_disk_quotas_and_resume(
    built: tuple[dict[str, Any], Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-MOS-004 canonical test: the mosaic is made tile by tile, reading only the window of
    each photo a tile needs; a disk quota is checked before writing; an interrupted run
    resumes where it stopped and gives the same raster."""
    from dsgeorref_geo.contexts.relative_mosaic.adapters import materializing

    document, out = built
    (mosaic,) = document["mosaics"]
    full = _read(out / mosaic["raster"])
    # windows only: every read is smaller than the photo it comes from
    reads: list[tuple[int, int]] = []
    original = materializing._window

    def spy(source: Any, u: Any, v: Any) -> Any:
        found = original(source, u, v)
        reads.append((found[0].size, source.size[0] * source.size[1]))
        return found

    monkeypatch.setattr(materializing, "_window", spy)
    report, code = _render(built, tmp_path / "inteiro")
    assert code == 0, report
    assert np.array_equal(_read(tmp_path / "inteiro" / "mosaico.tif"), full)
    assert reads and all(size < photo for size, photo in reads)
    monkeypatch.setattr(materializing, "_window", original)
    # quota: refused before anything is written
    report, code = _render(built, tmp_path / "quota", quota_gb=1e-6)
    assert code == 1 and "quota" in report["problems"][0]
    assert not (tmp_path / "quota" / "mosaico.tif").exists()
    # resume: half the tiles, then the rest in the same folder, the same raster
    tiles = [t["tile"] for t in mosaic["tiles"]]
    first = [f"{x},{y}" for x, y in tiles[: len(tiles) // 2]]
    assert _render(built, tmp_path / "retomada", tiles=first)[1] == 3  # partial
    assert _render(built, tmp_path / "retomada")[1] == 1  # not new: needs --resume
    report, code = _render(built, tmp_path / "retomada", resume=True)
    assert code == 0 and report["complete"]
    assert np.array_equal(_read(tmp_path / "retomada" / "mosaico.tif"), full)


def test_virtual_canonical_preview_and_on_demand_tiled_materialization(
    built: tuple[dict[str, Any], Path], tmp_path: Path
) -> None:
    """REQ-RMQ-003 canonical test: the document is the canonical, virtual mosaic and stays
    unchanged; a materialization of any tiles is made on demand and is exactly those tiles of
    the full one; photos that changed refuse it."""
    document, out = built
    (mosaic,) = document["mosaics"]
    before = (out / "mosaico-relativo.json").read_bytes()
    full = _read(out / mosaic["raster"])
    (x, y) = mosaic["tiles"][-1]["tile"]
    report, code = _render(built, tmp_path / "um-tile", tiles=[f"{x},{y}"])
    assert code == 3 and report["tiles_made"] == 1
    part = _read(tmp_path / "um-tile" / "mosaico.tif")
    tile = document["materialization"]["tile_px"]
    window = (slice(y * tile, (y + 1) * tile), slice(x * tile, (x + 1) * tile))
    assert np.array_equal(part[window], full[window])
    outside = np.ones(part.shape, bool)
    outside[window] = False
    assert not part[outside].any()  # nothing else was made
    assert (out / "mosaico-relativo.json").read_bytes() == before
    assert (out / mosaic["id"] / "previa.jpg").is_file()
    changed = json.loads(before)
    changed["photos"][0]["sha256"] = "0" * 64  # as if the photo had changed since
    stale = tmp_path / "antigo.json"
    stale.write_text(json.dumps(changed), encoding="utf-8")
    report, code = _render((changed, stale), tmp_path / "foto-mudou")
    assert code == 1 and "mudou" in report["problems"][0]


def test_hierarchical_tile_region_provenance_and_dense_on_demand_limits(
    built: tuple[dict[str, Any], Path], tmp_path: Path
) -> None:
    """REQ-RMR-004 canonical test: provenance per tile and per region (4 x 4 tiles), each
    level adding up to the one below; the per-pixel map only on demand, and counted in the
    disk quota."""
    from dsgeorref_geo.contexts.relative_mosaic.adapters.materializing import REGION

    document, _ = built
    (mosaic,) = document["mosaics"]
    for region in mosaic["regions"]:
        rx, ry = region["region"]
        inside = [
            t
            for t in mosaic["tiles"]
            if t["tile"][0] // REGION == rx and t["tile"][1] // REGION == ry
        ]
        assert region["tiles"] == len(inside)
        assert set(region["stack"]) == set().union(*(t["stack"] for t in inside))
        for name, count in region["chosen"].items():
            assert count == sum(t["chosen"].get(name, 0) for t in inside)
    assert _render(built, tmp_path / "sem-denso")[1] == 0
    assert not (tmp_path / "sem-denso" / "fontes.tif").exists()  # only on demand
    width, height = mosaic["width"], mosaic["height"]
    quota = width * height * 2 / 1024**3  # enough for the mosaic, not with the dense map
    assert _render(built, tmp_path / "denso", dense=True, quota_gb=quota)[1] == 1
    assert _render(built, tmp_path / "denso2", dense=True)[1] == 0
    assert (tmp_path / "denso2" / "fontes.tif").exists()


def test_leave_one_out_non_circular_reference_and_independent_sgv(
    built: tuple[dict[str, Any], Path], tmp_path: Path
) -> None:
    """REQ-MOS-005 canonical test: the mosaic used as the reference of a photo is made
    without that photo (leave-one-out), proven by its provenance; a reference that holds the
    photo is refused; the photo still has to estimate and pass its own SGV (the reference is
    an input, never a verdict)."""
    from dsgeorref_geo.contexts.relative_mosaic.adapters.render_command import non_circular

    document, _ = built
    (mosaic,) = document["mosaics"]
    photo = mosaic["photos"][2]
    report, code = _render(built, tmp_path / "loo", without=photo, dense=True)
    assert code == 0 and report["without"] == photo
    reference = _json(tmp_path / "loo" / "referencia.json")
    assert photo not in reference["photos_used"]
    assert all(photo not in t["stack"] for t in reference["tiles"])
    index = mosaic["photos"].index(photo)
    assert not np.any(_read(tmp_path / "loo" / "fontes.tif") == index)
    with pytest.raises(MosaicError, match="circular"):
        non_circular(mosaic["tiles"], photo)  # the full mosaic holds the photo
    assert _render(built, tmp_path / "x", without="desconhecida")[1] == 1
    # an input, never a verdict: the reference says nothing about any photo's acceptance
    assert not {"verdict", "accepted", "sgv"} & set(reference)
