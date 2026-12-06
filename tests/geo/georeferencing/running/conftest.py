"""Shared by the georef-run, georef-evaluate and georef-verify tests: a corpus built from
the synthetic pair (EPIC-023 Lote 4, EPIC-024 Lote 4)."""

import hashlib
import io
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CORPUS = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
GEOREF = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia"
POSITIVE, NEGATIVE = "faixa-a-par-1", "faixa-b-negativo-facil"


def refuse(_env):
    raise AssertionError("ops georef-run opens no session")


def run(*argv: str, command: str = "georef-run") -> tuple[int, dict]:
    out, err = io.StringIO(), io.StringIO()
    code = main.main(
        ["ops", command, *argv], {"DSGEOREF_LANGUAGE": "pt-BR"}, out, err, session=refuse
    )
    return code, json.loads(out.getvalue()) if out.getvalue() else {}


GRID = np.array([(x, y) for x in (150, 450, 750, 1050) for y in (140, 410, 690, 960)], float)


def _ground_truth(entry: dict, sha: dict, pair) -> bytes:
    """A gcp-set from the known geometry: the Owner's points, without marking error."""
    truth = pair.truth(GRID)
    document = {
        "schema_version": "1.0.0",
        "gcp_set_id": entry["gcp_set_id"],
        "target": {
            "asset_id": entry["target_asset_id"],
            "sha256": sha[entry["target_asset_id"]],
            "width": 1200,
            "height": 1100,
            "pixel_space": "column_row_from_top_left_corner",
        },
        "reference": {
            "asset_id": entry["reference_asset_id"],
            "sha256": sha[entry["reference_asset_id"]],
            "crs": "EPSG:32723",
            "axis_order": "easting_northing",
            "unit": "metre",
        },
        "method": "manual_homologous",
        "author_role": "owner",
        "created": "2026-12-06",
        "points": [
            {"point_id": i + 1, "target_px": list(GRID[i]), "reference_xy": list(truth[i])}
            for i in range(GRID.shape[0])
        ],
    }
    return json.dumps(document).encode()


@pytest.fixture
def corpus(tmp_path: Path, pair) -> tuple[Path, Path]:
    return build_corpus(tmp_path, pair)


def build_corpus(tmp_path: Path, pair) -> tuple[Path, Path]:
    """The example manifest with every target a copy of the synthetic photo and every
    reference a copy of the synthetic GeoTIFF; each pair looks at the whole reference."""
    root = tmp_path / "corpus"
    document = json.loads(
        (CORPUS / "examples/corpus-manifest.example.json").read_text(encoding="utf-8")
    )
    for asset in document["assets"]:
        source = pair.target if asset["role"] == "target" else pair.reference
        path = root / asset["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)
        data = path.read_bytes()
        asset.update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
        if asset["role"] == "target":
            asset["gsd_m"] = 2.5
    for item in document["pairs"]:
        item["reference_window"] = {"crs": "EPSG:32723", "bounds": list(pair.bounds)}
    sha = {a["asset_id"]: a["sha256"] for a in document["assets"]}
    for entry in document["gcp_sets"]:
        data = _ground_truth(entry, sha, pair)
        path = root / entry["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entry.update(sha256=hashlib.sha256(data).hexdigest(), points=GRID.shape[0])
    manifest = tmp_path / "manifesto.json"
    manifest.write_text(json.dumps(document), encoding="utf-8")
    return manifest, root


def matching_profile(tmp_path: Path, **detection) -> Path:
    document = json.loads(
        (GEOREF / "examples/matching-profile.example.json").read_text(encoding="utf-8")
    )
    document["detection"].update(tile_px=512, tile_overlap_px=32, **detection)
    path = tmp_path / "perfil.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path
