"""EPIC-052 Lote 2: georef-run exports the final GCPs next to each estimated candidate."""

import hashlib
import json
from pathlib import Path

import jsonschema
from conftest import GEOREF, NEGATIVE, POSITIVE, matching_profile, run
from dsgeorref_geo.contexts.georeferencing.domain.gcps import parse_gcp_selection_document

SCHEMA = json.loads((GEOREF / "gcp-selection.schema.json").read_text(encoding="utf-8"))
SELECTION = {"grid": 4, "per_cell": 8, "min_spacing": 0.02, "max_residual_factor": 3.0,
             "max_condition": 100.0}  # fmt: skip


def _profile(tmp_path: Path, selection: dict | None) -> Path:
    path = matching_profile(tmp_path)
    document = json.loads(path.read_text(encoding="utf-8"))
    document |= {"schema_version": "1.3.0", "pyramid": None, "gcp_selection": selection}
    document["estimation"]["benchmark"] = None
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _run(corpus, tmp_path: Path, selection: dict | None) -> tuple[int, dict, Path]:
    manifest, root = corpus
    out = tmp_path / "saida"
    args = [str(manifest), "--profile", str(_profile(tmp_path, selection)), "--out", str(out)]
    code, report = run(*args, "--root", str(root), "--pair", POSITIVE, "--pair", NEGATIVE)
    return code, report, out


def test_every_estimated_candidate_gets_its_gcps(corpus, tmp_path: Path) -> None:
    code, report, out = _run(corpus, tmp_path, SELECTION)
    assert code == 0, report
    rows = {r["pair_id"]: r for r in report["pairs"]}
    candidate_path = out / f"{POSITIVE}.json"
    candidate = json.loads(candidate_path.read_text(encoding="utf-8"))
    assert candidate["status"] == "estimated"
    document = json.loads((out / f"{POSITIVE}.gcps.json").read_text(encoding="utf-8"))
    jsonschema.validate(document, SCHEMA)
    selection = parse_gcp_selection_document(document)
    # it names the candidate file it was made from
    assert document["candidate_sha256"] == hashlib.sha256(candidate_path.read_bytes()).hexdigest()
    assert document["pair_id"] == POSITIVE
    # every correspondence the estimator looked at is there, used or discarded with a reason
    counts = candidate["correspondences"]
    summary = document["summary"]
    assert summary["correspondences"] == counts["candidates"]
    assert summary["discarded"]["estimator_outlier"] == counts["candidates"] - counts["inliers"]
    inliers = {tuple(round(v, 3) for v in p) for p in candidate["inliers"]["target_px"]}
    kept = [p for p in selection.points if p.reason != "estimator_outlier"]
    assert {p.target_px for p in kept} == inliers
    assert 0 < summary["used"] <= counts["inliers"] and summary["well_conditioned"]
    assert rows[POSITIVE]["gcps"] == {
        k: summary[k] for k in ("used", "coverage", "condition_number", "well_conditioned")
    }
    # a pair that was not estimated has no GCPs
    if rows[NEGATIVE]["status"] != "estimated":
        assert not (out / f"{NEGATIVE}.gcps.json").exists() and "gcps" not in rows[NEGATIVE]


def test_without_selection_nothing_changes(corpus, tmp_path: Path) -> None:
    code, report, out = _run(corpus, tmp_path, None)
    assert code == 0 and not list(out.glob("*.gcps.json"))
    assert all("gcps" not in r for r in report["pairs"])
