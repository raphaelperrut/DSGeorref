"""EPIC-022 Lote 3: `ops georef-search`, then `ops georef-run --search`, on the synthetic sheet."""

import hashlib
import io
import json
import shutil
from pathlib import Path

import jsonschema
import numpy as np
import pyproj
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.reference_discovery.domain import search as s

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CORPUS = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
SEARCH = ROOT / "contracts/contexts/reference_discovery/geo/busca-provavel"
GEOREF = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia"
PAIR = "faixa-a-par-1"


def refuse(_env):
    raise AssertionError("these commands open no session")


def run(command: str, *argv: str) -> tuple[int, dict]:
    out, err = io.StringIO(), io.StringIO()
    code = main.main(
        ["ops", command, *argv], {"DSGEOREF_LANGUAGE": "pt-BR"}, out, err, session=refuse
    )
    return code, json.loads(out.getvalue()) if out.getvalue() else {}


def _sheet_of(easting: float, northing: float) -> str:
    """The 1:250,000 INOM sheet holding a UTM 23S point (the synthetic sheet's centre)."""
    lon, lat = pyproj.Transformer.from_crs("EPSG:32723", "EPSG:4674", always_xy=True).transform(
        easting, northing
    )
    for half in "VXYZ":
        for quarter in "ABCD":
            code = f"SD-23-{half}-{quarter}"
            x0, y0, x1, y1 = s.inom_bounds(code)
            if x0 <= lon < x1 and y0 <= lat < y1:
                return code
    raise AssertionError("the synthetic sheet should fall in SD-23")


GRID = [(x, y) for x in (60.0, 220.0, 380.0, 540.0) for y in (50.0, 200.0, 360.0, 510.0)]


def _ground_truth(entry: dict, sha: dict, sheet) -> bytes:
    truth = sheet.truth(np.array(GRID))
    document = {
        "schema_version": "1.0.0",
        "gcp_set_id": entry["gcp_set_id"],
        "target": {
            "asset_id": entry["target_asset_id"],
            "sha256": sha[entry["target_asset_id"]],
            "width": 600,
            "height": 560,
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
            for i in range(len(GRID))
        ],
    }
    return json.dumps(document).encode()


@pytest.fixture
def corpus(tmp_path: Path, sheet) -> tuple[Path, Path, str]:
    root = tmp_path / "corpus"
    document = json.loads(
        (CORPUS / "examples/corpus-manifest.example.json").read_text(encoding="utf-8")
    )
    for asset in document["assets"]:
        path = root / asset["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(sheet.target if asset["role"] == "target" else sheet.reference, path)
        data = path.read_bytes()
        asset.update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
        if asset["role"] == "target":
            asset["gsd_m"] = 2.5
    sha = {a["asset_id"]: a["sha256"] for a in document["assets"]}
    for entry in document["gcp_sets"]:
        data = _ground_truth(entry, sha, sheet)
        path = root / entry["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entry.update(sha256=hashlib.sha256(data).hexdigest(), points=len(GRID))
    manifest = tmp_path / "manifesto.json"
    manifest.write_text(json.dumps(document), encoding="utf-8")
    x0, y0, x1, y1 = sheet.bounds
    return manifest, root, _sheet_of((x0 + x1) / 2, (y0 + y1) / 2)


def _profiles(tmp_path: Path) -> tuple[Path, Path]:
    search = json.loads(
        (SEARCH / "examples/search-profile.example.json").read_text(encoding="utf-8")
    )
    coarse = search["localization"]["matching_profile"]
    coarse["preparation"]["working_gsd_m"] = 6.0
    coarse["detection"].update(tile_px=1024, tile_overlap_px=32)
    search["window"]["min_size_m"] = 2000.0
    fine = json.loads(
        (GEOREF / "examples/matching-profile.example.json").read_text(encoding="utf-8")
    )
    fine["detection"].update(tile_px=512, tile_overlap_px=32)
    paths = tmp_path / "busca.json", tmp_path / "fino.json"
    for path, document in zip(paths, (search, fine), strict=True):
        path.write_text(json.dumps(document), encoding="utf-8")
    return paths


def test_search_then_match_with_the_first_window(tmp_path: Path, corpus, sheet) -> None:
    manifest, root, code = corpus
    search_profile, fine_profile = _profiles(tmp_path)
    found = tmp_path / "busca"
    status, summary = run(
        "georef-search",
        str(manifest),
        "--profile",
        str(search_profile),
        "--out",
        str(found),
        "--sheet",
        f"INOM:{code}",
        "--root",
        str(root),
        "--pair",
        PAIR,
    )
    assert status == 0 and summary["ok"] and summary["prior"]["code"] == code
    row = summary["targets"][0]
    assert row["status"] == "ranked" and row["first_source"] == "coarse_match"
    written = json.loads((found / "candidates.json").read_text(encoding="utf-8"))
    jsonschema.validate(
        written, json.loads((SEARCH / "reference-candidate-set.schema.json").read_text("utf-8"))
    )
    jsonschema.validate(
        json.loads((found / "request.json").read_text(encoding="utf-8")),
        json.loads((SEARCH / "search-request.schema.json").read_text("utf-8")),
    )
    out = tmp_path / "saida"
    status, ran = run(
        "georef-run",
        str(manifest),
        "--profile",
        str(fine_profile),
        "--out",
        str(out),
        "--root",
        str(root),
        "--pair",
        PAIR,
        "--search",
        str(found),
    )
    assert status == 0 and ran["window_source"] == "search"
    pair = ran["pairs"][0]
    assert pair["window"]["source"] == "search" and pair["window"]["rank"] == 1
    assert pair["window"]["origin"] == "coarse_match" and pair["status"] == "estimated"
    candidate = json.loads((out / f"{PAIR}.json").read_text(encoding="utf-8"))
    origin = candidate["window_origin"]
    assert origin["source"] == "search" and origin["rank"] == 1
    assert len(candidate["inliers"]["target_px"]) == candidate["correspondences"]["inliers"]


def test_a_search_of_another_corpus_is_refused(tmp_path: Path, corpus) -> None:
    manifest, root, code = corpus
    search_profile, fine_profile = _profiles(tmp_path)
    found = tmp_path / "busca"
    run(
        "georef-search",
        str(manifest),
        "--profile",
        str(search_profile),
        "--out",
        str(found),
        "--sheet",
        f"INOM:{code}",
        "--root",
        str(root),
        "--pair",
        PAIR,
    )
    summary = json.loads((found / "search.json").read_text(encoding="utf-8"))
    summary["corpus_digest"] = "0" * 64
    (found / "search.json").write_text(json.dumps(summary), encoding="utf-8")
    status, ran = run(
        "georef-run",
        str(manifest),
        "--profile",
        str(fine_profile),
        "--out",
        str(tmp_path / "o"),
        "--root",
        str(root),
        "--pair",
        PAIR,
        "--search",
        str(found),
    )
    assert status == 1 and "outro corpus" in ran["problems"][0]


def test_a_target_without_window_is_a_problem_not_a_fallback(tmp_path: Path, corpus) -> None:
    manifest, root, _ = corpus
    search_profile, fine_profile = _profiles(tmp_path)
    found = tmp_path / "busca"
    status, summary = run(
        "georef-search",
        str(manifest),
        "--profile",
        str(search_profile),
        "--out",
        str(found),
        "--sheet",
        "MI:0001",
        "--root",
        str(root),
        "--pair",
        PAIR,
    )  # far north of the sheet
    assert status == 0 and summary["targets"][0]["refusal"] == "no_reference_overlap"
    status, ran = run(
        "georef-run",
        str(manifest),
        "--profile",
        str(fine_profile),
        "--out",
        str(tmp_path / "o"),
        "--root",
        str(root),
        "--pair",
        PAIR,
        "--search",
        str(found),
    )
    assert status == 3 and "não deu janela" in ran["pairs"][0]["problem"]


@pytest.mark.parametrize("sheet_arg", ["1991", "UTM:23S", "MI:"])
def test_a_malformed_sheet_is_unusable(tmp_path: Path, corpus, sheet_arg: str) -> None:
    manifest, root, _ = corpus
    search_profile, _ = _profiles(tmp_path)
    status, summary = run(
        "georef-search",
        str(manifest),
        "--profile",
        str(search_profile),
        "--out",
        str(tmp_path / "b"),
        "--sheet",
        sheet_arg,
        "--root",
        str(root),
    )
    assert status == 1 and summary["ok"] is False


def test_a_changed_file_is_a_problem(tmp_path: Path, corpus) -> None:
    manifest, root, code = corpus
    search_profile, _ = _profiles(tmp_path)
    (root / "alvos/faixa-a-alvo-1.tif").write_bytes(b"outra coisa")
    status, summary = run(
        "georef-search",
        str(manifest),
        "--profile",
        str(search_profile),
        "--out",
        str(tmp_path / "b"),
        "--sheet",
        f"INOM:{code}",
        "--root",
        str(root),
        "--pair",
        PAIR,
    )
    assert status == 3 and "SHA-256" in summary["problems"][0]


def test_the_search_is_measured_on_the_ground_truth(tmp_path: Path, corpus, sheet) -> None:
    manifest, root, code = corpus
    search_profile, _ = _profiles(tmp_path)
    found = tmp_path / "busca"
    run(
        "georef-search",
        str(manifest),
        "--profile",
        str(search_profile),
        "--out",
        str(found),
        "--sheet",
        f"INOM:{code}",
        "--root",
        str(root),
        "--pair",
        PAIR,
    )
    status, report = run(
        "georef-search-evaluate", str(manifest), "--search", str(found), "--root", str(root)
    )
    assert status == 0 and report["ok"], report["problems"]
    target = report["targets"][0]
    assert target["hit_rank"] == 1 and target["hit_source"] == "coarse_match"
    assert target["hit_coverage"] == 1.0 and target["first_coverage"] == 1.0
    assert target["localization_error_m"] < 50  # coarse GSD 6 m, threshold 5 px
    summary = report["splits"]["development"]
    assert summary["targets"] == 1 and summary["hit_within_1"] == 1 and summary["coarse_kept"] == 1


def test_evaluating_a_search_of_another_corpus_is_refused(tmp_path: Path, corpus) -> None:
    manifest, root, code = corpus
    search_profile, _ = _profiles(tmp_path)
    found = tmp_path / "busca"
    run(
        "georef-search",
        str(manifest),
        "--profile",
        str(search_profile),
        "--out",
        str(found),
        "--sheet",
        f"INOM:{code}",
        "--root",
        str(root),
        "--pair",
        PAIR,
    )
    summary = json.loads((found / "search.json").read_text(encoding="utf-8"))
    summary["corpus_digest"] = "0" * 64
    (found / "search.json").write_text(json.dumps(summary), encoding="utf-8")
    status, report = run(
        "georef-search-evaluate", str(manifest), "--search", str(found), "--root", str(root)
    )
    assert status == 1 and "outro corpus" in report["problems"][0]
