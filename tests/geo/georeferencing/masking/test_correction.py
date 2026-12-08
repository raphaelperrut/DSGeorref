"""EPIC-045 Lote 3: the analysis mask is seen, corrected and versioned (REQ-MSK-003). A
correction is a new version that names its parent, author and reason; neither the photo
nor any earlier version ever changes."""

import copy
import hashlib
import io
import json
import warnings
from pathlib import Path

import cv2
import jsonschema
import numpy as np
import pytest
import rasterio
from conftest import EMPTY, METADATA, TERRAIN
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.georeferencing.adapters.masking.commands import (
    mask_build_file,
    mask_correct_file,
    mask_preview_file,
)
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg
from dsgeorref_geo.contexts.georeferencing.domain import masking as mk
from rasterio.errors import NotGeoreferencedWarning

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/mascara-analitica"
PROFILE = CONTRACT / "examples/mask-profile.example.json"
EXAMPLE = CONTRACT / "examples/mask-correction.example.json"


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


def _files(*folders: Path) -> dict[str, str]:
    return {str(f): _sha(f) for folder in folders for f in sorted(folder.iterdir())}


def _correction(tmp: Path, parent: Path, polygons: list, name: str = "c.json") -> Path:
    document = _json(EXAMPLE)
    document.update(parent_sha256=_sha(parent / "analysis-mask.json"), polygons=polygons)
    path = tmp / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


CLOUD = [[900, 500], [1100, 500], [1100, 650], [900, 650]]  # a cloud over the terrain
LEGEND = [[880, 1720], [1220, 1720], [1220, 1780], [880, 1780]]  # the legend block


def test_adaptive_mask_preview_correction_versioning(scanned, tmp_path: Path) -> None:
    """REQ-MSK-003 canonical test."""
    first = tmp_path / "v1"
    assert mask_build_file(scanned.path, PROFILE, first)[1] == 0
    photo_sha = _sha(scanned.path)
    # Visible: the preview tints the empty border red and the marks amber, keeps the
    # terrain grey, and says how to go from preview pixels back to photo pixels.
    report, code = mask_preview_file(first, scanned.path, tmp_path / "v1.png", 500)
    assert code == 0 and report["width"] == 500 and report["version"] == 0
    image = cv2.imread(str(tmp_path / "v1.png"))
    assert report["scale"] == pytest.approx(scanned.truth.shape[1] / 500, rel=1e-3)
    blue, red = image[..., 0].astype(int), image[..., 2].astype(int)
    small = cv2.resize(_classes(first), (500, image.shape[0]), interpolation=cv2.INTER_NEAREST)
    assert ((red - blue)[small == EMPTY] > 40).mean() > 0.95
    inner = cv2.erode((small == TERRAIN).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    assert (np.abs(red - blue)[inner] <= 1).all()  # terrain untouched: grey
    assert (red > blue)[small == METADATA].mean() > 0.95
    # Correctable: a cloud leaves the analysis, the legend becomes metadata at once.
    before = _files(first) | {str(scanned.path): photo_sha}
    polygons = [
        {"class": "empty_border", "points": CLOUD},
        {"class": "marginal_metadata", "points": LEGEND},
    ]
    second = tmp_path / "v2"
    document, code = mask_correct_file(first, _correction(tmp_path, first, polygons), second)
    assert code == 0
    jsonschema.validate(document, _json(CONTRACT / "analysis-mask.schema.json"))
    old, new = _classes(first), _classes(second)
    assert (new[500:650, 900:1100] == EMPTY).all()  # centres inside the cloud
    assert (new[1720:1780, 880:1220] == METADATA).all()
    changed = old != new
    assert not changed[:499].any() and not changed[651:1719].any()  # nothing else moved
    # Versioned and auditable: the parent, who, why, when and how much.
    assert document["parent_sha256"] == _sha(first / "analysis-mask.json")
    entry = document["corrections"][0]
    assert entry["author"] == "Owner" and entry["reason"] and entry["created"] == "2026-12-08"
    assert entry["polygons"] == 2 and entry["changed_px"] == int(changed.sum())
    assert document["photo"] == _json(first / "analysis-mask.json")["photo"]
    assert document["areas"]["terrain"] < _json(first / "analysis-mask.json")["areas"]["terrain"]
    # A third version chains on the second; the history only grows.
    third = tmp_path / "v3"
    back = [{"class": "terrain", "points": CLOUD}]
    document, code = mask_correct_file(second, _correction(tmp_path, second, back, "d"), third)
    assert code == 0 and len(document["corrections"]) == 2
    assert document["parent_sha256"] == _sha(second / "analysis-mask.json")
    assert (_classes(third)[500:650, 900:1100] == TERRAIN).all()
    # Without modifying the original: the photo and every earlier version are as they were.
    assert _files(first) | {str(scanned.path): _sha(scanned.path)} == before
    report, code = mask_preview_file(third, scanned.path, tmp_path / "v3.png", 500)
    assert code == 0 and report["version"] == 2


def test_corrections_are_refused_when_they_do_not_fit(scanned, tmp_path: Path) -> None:
    first = tmp_path / "v1"
    assert mask_build_file(scanned.path, PROFILE, first)[1] == 0
    cloud = [{"class": "empty_border", "points": CLOUD}]
    good = _correction(tmp_path, first, cloud)
    assert mask_correct_file(first, good, tmp_path / "v2")[1] == 0
    assert mask_correct_file(first, good, tmp_path / "v2")[1] == 3  # versions are immutable
    stale = _json(good) | {"parent_sha256": "0" * 64}
    (tmp_path / "s.json").write_text(json.dumps(stale), encoding="utf-8")
    report, code = mask_correct_file(first, tmp_path / "s.json", tmp_path / "x")
    assert code == 3 and "parent_sha256" in report["problems"][0]
    everything = [[0, 0], [2000, 0], [2000, 1800], [0, 1800]]
    empty = _correction(tmp_path, first, [{"class": "empty_border", "points": everything}])
    assert mask_correct_file(first, empty, tmp_path / "y")[1] == 3  # no terrain left
    outside = _correction(
        tmp_path, first, [{"class": "terrain", "points": [[0, 0], [9e3, 0], [0, 9]]}]
    )
    assert mask_correct_file(first, outside, tmp_path / "z")[1] == 3
    other = tmp_path / "outra.tif"
    other.write_bytes(scanned.path.read_bytes() + b"\0")
    assert mask_preview_file(first, other, tmp_path / "p.png", 500)[1] == 3
    assert mask_preview_file(first, scanned.path, tmp_path / "p.png", 10)[1] == 1


def test_correction_documents_fail_closed() -> None:
    base = _json(EXAMPLE)
    jsonschema.validate(base, _json(CONTRACT / "mask-correction.schema.json"))
    assert mk.parse_correction(base).polygons[0].value == EMPTY
    # The example corrects the example mask.
    assert base["parent_sha256"] == _sha(CONTRACT / "examples/analysis-mask.example.json")
    for change in (
        lambda d: d.update(author=" "),
        lambda d: d.update(created="08/12/2026"),
        lambda d: d.update(parent_sha256="abc"),
        lambda d: d.update(polygons=[]),
        lambda d: d["polygons"][0].update({"class": "nuvem"}),
        lambda d: d["polygons"][0].update(points=[[0, 0], [1, 1]]),
        lambda d: d["polygons"][0].update(points=[[0, 0], [1, True], [2, 2]]),
        lambda d: d.update(extra=1),
    ):
        bad = copy.deepcopy(base)
        change(bad)
        with pytest.raises(hg.GeoreferencingError):
            mk.parse_correction(bad)


def test_the_cli_previews_and_corrects(scanned, tmp_path: Path) -> None:
    first = tmp_path / "v1"
    assert mask_build_file(scanned.path, PROFILE, first)[1] == 0
    env = {"DSGEOREF_LANGUAGE": "pt-BR"}
    out = io.StringIO()
    argv = ["ops", "mask-preview", str(first), "--photo", str(scanned.path)]
    assert main.main([*argv, "--out", str(tmp_path / "p.png")], env, out, io.StringIO()) == 0
    assert json.loads(out.getvalue())["mask_sha256"] == _sha(first / "analysis-mask.json")
    fix = _correction(tmp_path, first, [{"class": "empty_border", "points": CLOUD}])
    argv = ["ops", "mask-correct", str(first), "--correction", str(fix)]
    assert main.main(argv, env, io.StringIO(), io.StringIO()) == 1  # --out or --target
    out = io.StringIO()
    assert main.main([*argv, "--out", str(tmp_path / "v2")], env, out, io.StringIO()) == 0
    assert len(json.loads(out.getvalue())["corrections"]) == 1


def test_masks_and_their_corrections_are_published_as_support_sets(scanned, tmp_path: Path) -> None:
    """EPIC-046 Lote 3: a mask and its corrected version are ArtifactSets; the corrected one
    names, among its inputs, the version it corrects and the correction applied."""
    from dsgeorref.contexts.artifact_provenance.adapters.artifactset import publishing
    from dsgeorref.contexts.artifact_provenance.adapters.artifactset.loading import (
        load_profiles,
        load_registry,
    )
    from dsgeorref.contexts.artifact_provenance.adapters.artifactset.ports import load_ports

    kinds = load_registry()
    registry = (kinds, load_profiles(kinds))
    first = tmp_path / "v1"
    assert mask_build_file(scanned.path, PROFILE, first)[1] == 0
    fix = _correction(tmp_path, first, [{"class": "empty_border", "points": CLOUD}])
    assert mask_correct_file(first, fix, tmp_path / "v2")[1] == 0
    published = {}
    for name in ("v1", "v2"):
        request = _json(tmp_path / name / "publication-request.json")
        published[name] = publishing.publish(
            request, tmp_path / name, tmp_path / "sets", load_ports(), registry
        )
    manifest = _json(tmp_path / "sets" / published["v2"]["artifact_set_id"] / "manifest.json")
    shas = {i["sha256"] for i in manifest["inputs"]}
    assert {_sha(first / "analysis-mask.json"), _sha(fix), _sha(scanned.path)} <= shas
    mask = next(a for a in manifest["artifacts"] if a["artifact_kind"] == "ANALYSIS_MASK")
    assert mask["role"] == "PRIMARY" and mask["geospatial"]["crs"] is None
