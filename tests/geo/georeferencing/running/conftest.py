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


def make_project(base: Path, candidates: Path) -> Path:
    """A georeferencing project for the synthetic scenes (AST-10 camera; the terrain model
    of the camera tests, hills of ±300 m, over UTM 23S around 200 km E, 8500 km N), and
    `ops camera-fit --project` over a run: its photos' poses next to their candidates.
    `ops reference-graph` always needs one (decision of the Owner, 15/12/2026)."""
    import rasterio
    from dsgeorref_geo.contexts.georeferencing.adapters.camera.command import camera_fit_file
    from dsgeorref_geo.contexts.georeferencing.adapters.camera.setup import (
        no_terminal,
        project_setup_file,
    )
    from rasterio.transform import from_origin

    folder = base / "mdt"
    folder.mkdir()
    centres = np.arange(500) * 0.002 + 0.001
    lon, lat = np.meshgrid(-48.0 + centres, -13.0 - centres)
    terrain = 700 + 300 * np.sin((lon + 48) * 25) * np.cos((lat + 14) * 20)
    options = {"driver": "GTiff", "width": 500, "height": 500, "count": 1, "dtype": "int32"}
    options |= {"crs": "EPSG:4326", "transform": from_origin(-48.0, -13.0, 0.002, 0.002)}
    with rasterio.open(folder / "s14w048.tif", "w", nodata=-32768, **options) as dst:
        dst.write(np.round(terrain * 100).astype(np.int32)[None])
    given = {"name": "Faixa", "kind": "ast10", "dem": str(folder), "dem_preset": "fathomdem"}
    path = base / "projeto.json"
    report, code = project_setup_file(path, given, no_terminal, ROOT)
    assert code == 0, report
    assert camera_fit_file(candidates, None, None, None, None, path)[1] == 0
    return path


def graph_run(args: list[str], project: Path | None, rule: bool) -> tuple[int, dict]:
    """`ops reference-graph` with the project. The synthetic scenes are flat pictures of a
    plane: the orthophoto rule (only orthophotos as references and as recovered photos)
    never lets anything through there, so a test of the search's mechanics waives it
    (`rule=False`); the rule itself is tested with `rule=True`."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.graph_project import (
        Projected,
    )

    extra = [] if project is None or "--project" in args else ["--project", str(project)]
    with pytest.MonkeyPatch.context() as patch:
        if not rule:
            patch.setattr(Projected, "refuses", lambda _self, _pose: None)
            patch.setattr(Projected, "judge", lambda _self, _candidate: None)
        return run(*args, *extra, command="reference-graph")
