"""EPIC-048 Lote 3, canonical test of REQ-MTD-001: the extraction of marginal metadata is
optional, records confidence and provenance, and never changes the georeferencing.

The same corpus is matched and verified twice: once as it is, and once after the whole
marginal metadata flow ran over the target photo, its files left beside the photo in the
corpus folder (mask, regions, first reading, a person's review, capture metadata). The
candidates and the SGV verdicts are the same, byte for byte; no file of the corpus
changed; and the output grid measured with the capture metadata is the grid measured
without it."""

import hashlib
import json
from pathlib import Path

from conftest import NEGATIVE, POSITIVE, matching_profile, run
from dsgeorref_geo.contexts.georeferencing.adapters.marginal.commands import (
    metadata_capture_file,
    metadata_extract_file,
    metadata_regions_file,
    metadata_review_file,
)
from dsgeorref_geo.contexts.georeferencing.adapters.masking.commands import mask_build_file
from dsgeorref_geo.contexts.georeferencing.adapters.output.commands import output_grid_file
from dsgeorref_geo.contexts.georeferencing.domain import marginal as mg
from test_georef_verify import verify

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
GEO = ROOT / "contracts/contexts/georeferencing/geo"
MASK_PROFILE = GEO / "mascara-analitica/examples/mask-profile.example.json"
OUTPUT_PROFILE = GEO / "saida-cog/examples/output-profile.example.json"


def _files(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _match_and_verify(tmp_path: Path, manifest: Path, root: Path, name: str) -> Path:
    out = tmp_path / name
    argv = [str(manifest), "--profile", str(matching_profile(tmp_path)), "--out", str(out)]
    code, summary = run(*argv, "--root", str(root), "--pair", POSITIVE, "--pair", NEGATIVE)
    assert code == 0 and summary["problems"] == 0
    code, report = verify(manifest, root, out, tmp_path / f"{name}-vereditos")
    assert code in (0, 3) and len(report["pairs"]) == 2
    return out


def _metadata_beside(photo: Path) -> tuple[Path, dict]:
    """The whole flow, its files in `metadados/` beside the photo: mask, regions, a first
    reading (no OCR engine: deterministic), a person's review, capture metadata."""
    folder = photo.parent / "metadados"
    assert mask_build_file(photo, MASK_PROFILE, folder / "mascara")[1] == 0
    assert metadata_regions_file(photo, folder / "mascara", folder / "regioes")[1] == 0
    first, code = metadata_extract_file(folder / "regioes", folder / "v1.json", engine="none")
    assert code == 0 and first["document"]["fields"] == []
    review = {
        "schema_version": "1.0.0",
        "parent_sha256": first["sha256"],
        "author": "Owner",
        "reason": "transcrição da margem",
        "created": "2026-12-09",
        "changes": [
            {"action": "add", "name": "scale", "raw": "1:25.000", "region": None},
            {"action": "add", "name": "photo_number", "raw": "0123", "region": None},
            {"action": "add", "name": "focal_length_mm", "raw": "152,4 mm", "region": None},
        ],
    }
    (folder / "revisao.json").write_text(json.dumps(review), encoding="utf-8")
    second, code = metadata_review_file(
        folder / "v1.json", folder / "revisao.json", folder / "v2.json"
    )
    assert code == 0
    found = mg.parse_metadata(second["document"])
    assert found.parent_sha256 == first["sha256"]  # provenance: the version it reviews
    assert all(e.confidence == 1.0 for e in found.entries)  # confidence recorded
    assert (folder / "v2.publication-request.json").is_file()
    capture, code = metadata_capture_file(folder / "v2.json", folder / "captura.json", 1200)
    assert code == 0 and capture["used"] == ["focal_length_mm", "scale"]
    return folder / "captura.json", capture["document"]


def test_optional_metadata_extraction_no_geometry_side_effect(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    entry = json.loads(manifest.read_text(encoding="utf-8"))
    target = next(p["target_asset_id"] for p in entry["pairs"] if p["pair_id"] == POSITIVE)
    photo = root / next(a["path"] for a in entry["assets"] if a["asset_id"] == target)
    before = _files(root)
    without = _match_and_verify(tmp_path, manifest, root, "sem")

    capture_path, capture = _metadata_beside(photo)
    after = _files(root)
    assert {k: v for k, v in after.items() if k in before} == before  # nothing changed
    assert any(
        k.startswith(f"{Path(photo).parent.relative_to(root).as_posix()}/metadados/") for k in after
    )
    with_metadata = _match_and_verify(tmp_path, manifest, root, "com")

    for name in (f"{POSITIVE}.json", f"{NEGATIVE}.json"):
        assert (without / name).read_bytes() == (with_metadata / name).read_bytes()
        verdicts = (tmp_path / "sem-vereditos" / name, tmp_path / "com-vereditos" / name)
        assert verdicts[0].read_bytes() == verdicts[1].read_bytes()

    # The capture metadata only adds a comparison: the measured grid is the same.
    candidate = with_metadata / f"{POSITIVE}.json"
    plain, code = output_grid_file(candidate, OUTPUT_PROFILE)
    assert code == 0
    compared, code = output_grid_file(candidate, OUTPUT_PROFILE, capture_path)
    assert code == 0 and capture["scale_denominator"] == 25000
    for key in ("technical", "delivery", "photo", "candidate"):
        assert compared[key] == plain[key]
