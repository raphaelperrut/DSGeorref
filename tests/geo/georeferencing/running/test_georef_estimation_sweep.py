"""EPIC-051 Lote 3: `ops georef-estimation-sweep`, one matching per pair, many estimations."""

import json
from pathlib import Path

import jsonschema
import pytest
from conftest import NEGATIVE, POSITIVE, ROOT, matching_profile, run
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import sweeping
from dsgeorref_geo.contexts.georeferencing.adapters import pipeline
from dsgeorref_geo.contexts.georeferencing.domain import homography

SCHEMA = (
    ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia"
    "/estimation-sweep.schema.json"
)


def _sweep(corpus, tmp_path: Path, *extra: str) -> tuple[int, dict, Path]:
    manifest, root = corpus
    tmp_path.mkdir(parents=True, exist_ok=True)
    profile = matching_profile(tmp_path)
    out = tmp_path / "varredura"
    args = [str(manifest), "--profile", str(profile), "--out", str(out), "--root", str(root)]
    code, report = run(*args, "--pair", POSITIVE, "--pair", NEGATIVE, *extra,
                       command="georef-estimation-sweep")  # fmt: skip
    return code, report, out


def test_one_matching_many_estimations(corpus, tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []
    real = pipeline.correspondences

    def counted(target, reference, profile, seed):
        calls.append(profile.sha256)
        return real(target, reference, profile, seed)

    monkeypatch.setattr(pipeline, "correspondences", counted)
    code, _, _ = _sweep(corpus, tmp_path / "uma", "--grid", "USAC_MAGSAC:5")
    # In the synthetic corpus every target is the same photo and every reference the same
    # GeoTIFF, so both pairs have identical inputs (same SHA-256, window and matching):
    # inside a sweep they share one MatchSet.
    once = len(calls)
    assert code == 0 and once == 1
    calls.clear()
    code, report, out = _sweep(corpus, tmp_path, "--grid", "USAC_MAGSAC:3,5", "--grid", "RANSAC:5")
    assert code == 0 and report["ok"], report
    assert [v["variant"] for v in report["variants"]] == [
        "usac_magsac-3px",
        "usac_magsac-5px",
        "ransac-5px",
    ]
    assert len(calls) == once  # each pair matched once for the three variants
    assert json.loads((out / "sweep.json").read_text("utf-8")) == report
    jsonschema.validate(report, json.loads(SCHEMA.read_text("utf-8")))
    shas = [v["profile_sha256"] for v in report["variants"]]
    # the example profile is already provisional USAC_MAGSAC at 5 px: that variant IS it
    assert len(set(shas)) == 3 and shas[1] == report["base_profile"]["sha256"]
    for row in report["variants"]:
        folder = out / row["folder"]
        variant = homography.parse_profile(
            json.loads((out / "perfis" / f"{row['variant']}.json").read_text("utf-8"))
        )
        assert variant.provisional and variant.sha256 == row["profile_sha256"]
        assert variant.estimation.method == row["method"]
        assert variant.estimation.threshold_px == row["threshold_px"]
        ran = json.loads((folder / "run.json").read_text("utf-8"))
        assert ran["profile"]["sha256"] == row["profile_sha256"]
        candidate = json.loads((folder / f"{POSITIVE}.json").read_text("utf-8"))
        assert candidate["estimation"]["method"] == row["method"]
        assert candidate["estimation"]["threshold_px"] == row["threshold_px"]
        assert candidate["status"] == "estimated"
        # an ordinary run folder: georef-evaluate reads it as any other
        args = [str(corpus[0]), "--candidates", str(folder), "--root", str(corpus[1])]
        code, evaluated = run(*args, command="georef-evaluate")
        assert code in (0, 3) and evaluated["pairs"], evaluated
    # outside a sweep nothing is shared: every run matches anew
    calls.clear()
    manifest, root = corpus
    for name in ("r1", "r2"):
        args = [str(manifest), "--profile", str(out / "perfis" / "ransac-5px.json")]
        args += ["--out", str(tmp_path / name), "--root", str(root), "--pair", POSITIVE]
        assert run(*args, "--pair", NEGATIVE)[0] == 0
    assert len(calls) == 4  # two runs x two pairs: nothing kept outside a sweep


def test_the_default_grid_is_d4() -> None:
    assert sweeping.parse_grid(()) == tuple(
        (m, t) for m in ("USAC_MAGSAC", "RANSAC") for t in (2.0, 3.0, 5.0, 8.0, 12.0)
    )
    for bad in ("LMEDS:3", "USAC_MAGSAC", "RANSAC:0", "RANSAC:x"):
        with pytest.raises(ValueError):
            sweeping.parse_grid([bad])
    with pytest.raises(ValueError, match="repetidas"):
        sweeping.parse_grid(["RANSAC:3,3"])


def test_unusable_inputs(corpus, tmp_path: Path) -> None:
    code, report, out = _sweep(corpus, tmp_path, "--grid", "LMEDS:3")
    assert code == 1 and "grade inválida" in report["problems"][0]
    out.mkdir(exist_ok=True)
    (out / "antigo.txt").write_text("x", encoding="utf-8")
    code, report, _ = _sweep(corpus, tmp_path, "--grid", "RANSAC:3")
    assert code == 1 and "já tem conteúdo" in report["problems"][0]
    code, report, _ = _sweep(corpus, tmp_path / "b", "--modelpack", "x.json")
    assert code == 1 and "--pack-dir" in report["problems"][0]
