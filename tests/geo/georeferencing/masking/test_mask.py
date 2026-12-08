"""EPIC-045 Lotes 1 and 2: the adaptive analysis mask (REQ-MSK-001/002). Border without
terrain, near black or near white, is left out of the analysis, measured on the photo's
own tones; marks on the border are told apart from it; the photo stays whole, in the file
and in the output."""

import copy
import hashlib
import io
import json
import warnings
from pathlib import Path

import jsonschema
import numpy as np
import pytest
import rasterio
from conftest import EMPTY, FILM, FRAME, METADATA, TERRAIN
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.georeferencing.adapters.masking.commands import mask_build_file
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg
from dsgeorref_geo.contexts.georeferencing.domain import masking as mk
from dsgeorref_geo.contexts.georeferencing.domain import output as out
from rasterio.errors import NotGeoreferencedWarning

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/mascara-analitica"
PROFILE = CONTRACT / "examples/mask-profile.example.json"


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _classes(folder: Path) -> np.ndarray:
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(folder / "analysis-mask.tif") as src,
    ):
        return np.asarray(src.read(1))


@pytest.fixture(scope="module")
def built(scanned, tmp_path_factory: pytest.TempPathFactory) -> tuple[dict, np.ndarray, str]:
    before = _sha(scanned.path)
    folder = tmp_path_factory.mktemp("mascara")
    document, code = mask_build_file(scanned.path, PROFILE, folder, before)
    assert code == 0, document
    return document, _classes(folder), before


def test_near_black_white_border_excluded_without_crop(scanned, built) -> None:
    """REQ-MSK-001 canonical test."""
    for name in ("mask-profile", "analysis-mask"):
        schema = _json(CONTRACT / f"{name}.schema.json")
        jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(_json(PROFILE), _json(CONTRACT / "mask-profile.schema.json"))
    document, classes, before = built
    jsonschema.validate(document, _json(CONTRACT / "analysis-mask.schema.json"))
    truth = scanned.truth
    # The frame of tones 1 to 3 and the film edge of 252 to 254 are out of the analysis.
    frame = truth == EMPTY
    assert (classes[frame] != TERRAIN).mean() > 0.995
    assert (classes[:, :FILM] != TERRAIN).all()  # the near-white film edge
    # Terrain stays terrain, but for the thin safety band along the frame.
    inner = truth == TERRAIN
    assert (classes[inner] == TERRAIN).mean() > 0.98
    # A very dark patch inside the photo is terrain: it does not reach the edge.
    assert (classes[scanned.shadow] == TERRAIN).all()
    # Measured on the photo itself, every side has its own depth.
    border = document["border_px"]
    assert FRAME - 5 <= border["top"] <= FRAME + 60
    assert border["left"] >= FRAME + FILM - 5
    assert sum(document["areas"].values()) == pytest.approx(1.0, abs=1e-5)
    assert document["areas"]["terrain"] > 0.75
    # Without crop: the photo is untouched, and the output keeps every pixel of it.
    assert _sha(scanned.path) == before == document["photo"]["sha256"]
    width, height = document["photo"]["width"], document["photo"]["height"]
    corners = np.array([0.5, width - 0.5]), np.array([0.5, height - 0.5])
    assert out.inside(*corners, (width, height)).all()


def test_marginal_metadata_pixels_preserved_and_classified(scanned, built) -> None:
    """REQ-MSK-002 canonical test: fiducial crosses and the legend on the frame are
    marginal metadata, never terrain nor empty frame, and the photo keeps them."""
    document, classes, before = built
    truth = scanned.truth
    marks = truth == METADATA
    assert (classes[marks] != TERRAIN).all()
    assert (classes[marks] == METADATA).mean() > 0.99
    # The empty frame stays empty: only the stroke's own surroundings join the marks.
    assert (classes[truth == EMPTY] == METADATA).mean() < 0.03
    assert (classes[:, : FILM - 5] == EMPTY).all()  # the white film edge is no mark
    assert document["areas"]["marginal_metadata"] > 0
    # Telling the marks apart costs the terrain nothing.
    assert (classes[truth == TERRAIN] == TERRAIN).mean() > 0.98
    assert (classes[scanned.shadow] == TERRAIN).all()
    # Preserved: the photo, marks included, is never changed.
    assert _sha(scanned.path) == before == document["photo"]["sha256"]


def test_the_mask_is_refused_when_little_terrain_is_left(scanned, tmp_path: Path) -> None:
    strict = _json(PROFILE)
    strict["border"]["min_terrain_ratio"] = 0.99
    path = tmp_path / "estrito.json"
    path.write_text(json.dumps(strict), encoding="utf-8")
    report, code = mask_build_file(scanned.path, path, tmp_path / "a")
    assert code == 3 and "terreno" in report["problems"][0]
    assert not (tmp_path / "a" / "analysis-mask.json").exists()
    assert mask_build_file(scanned.path, PROFILE, tmp_path / "b", "0" * 64)[1] == 3
    assert mask_build_file(tmp_path / "nada.tif", PROFILE, tmp_path / "c")[1] == 1


def test_profiles_fail_closed() -> None:
    base = _json(PROFILE)
    mk.parse_mask_profile(base)
    for change in (
        lambda d: d["border"].update(smoothing_px=4),
        lambda d: d["border"].update(max_border_ratio=0.6),
        lambda d: d["tones"].update(dark_quantile=0.5),
        lambda d: d["tones"].pop("light_ratio"),
        lambda d: d.update(extra=1),
        lambda d: d.pop("metadata"),
        lambda d: d["metadata"].update(background_px=30),
        lambda d: d["metadata"].update(contrast=0),
        lambda d: d["metadata"].update(min_area_px=0),
    ):
        bad = copy.deepcopy(base)
        change(bad)
        with pytest.raises(hg.GeoreferencingError):
            mk.parse_mask_profile(bad)


def test_the_cli_builds_once(scanned, tmp_path: Path) -> None:
    argv = ["ops", "mask-build", str(scanned.path), "--mask-profile", str(PROFILE)]
    argv += ["--out", str(tmp_path / "m")]
    stdout, err = io.StringIO(), io.StringIO()
    assert main.main(argv, {"DSGEOREF_LANGUAGE": "pt-BR"}, stdout, err) == 0
    assert json.loads(stdout.getvalue())["algorithm"] == mk.ALGORITHM
    again = main.main(argv, {"DSGEOREF_LANGUAGE": "pt-BR"}, io.StringIO(), err)
    assert again == 3  # masks are immutable: a new mask goes to a new folder


def test_the_example_is_what_the_build_writes(scanned, built) -> None:
    document, _, _ = built
    example = _json(CONTRACT / "examples/analysis-mask.example.json")
    assert example == document  # the synthetic scan of conftest.py rebuilds the example
