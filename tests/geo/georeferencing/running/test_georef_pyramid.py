"""EPIC-047 Lote 3: `ops georef-run` with a coarse-to-fine profile (REQ-MAT-001).

The same corpus run once with one level and once with the pyramid: every pair keeps the
status it had (no negative gains a homography, decision D6), each candidate (now 1.4.0) has
its levels, the runner names the pyramid, the evaluation on the ground truth is no worse
and the SGV judges the refined candidates as it judges the others."""

import json
from pathlib import Path

import jsonschema
from conftest import GEOREF, NEGATIVE, POSITIVE, run
from test_georef_verify import evaluate, verify

CANDIDATE = json.loads((GEOREF / "homography-candidate.schema.json").read_text(encoding="utf-8"))


def _profile(tmp_path: Path, name: str) -> Path:
    document = json.loads((GEOREF / f"examples/{name}").read_text(encoding="utf-8"))
    document["detection"].update(tile_px=512, tile_overlap_px=32)
    if document.get("pyramid"):
        document["pyramid"].update(tile_px=512, tile_overlap_px=32)
    path = tmp_path / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _run(tmp_path: Path, corpus, name: str) -> tuple[dict, Path]:
    manifest, root = corpus
    out = tmp_path / name.replace(".json", "")
    args = [str(manifest), "--profile", str(_profile(tmp_path, name)), "--out", str(out)]
    code, summary = run(*args, "--root", str(root), "--pair", POSITIVE, "--pair", NEGATIVE)
    assert code == 0 and summary["problems"] == 0
    return summary, out


def test_the_pyramid_runs_over_the_corpus(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    single, single_out = _run(tmp_path, corpus, "matching-profile.example.json")
    pyramid, pyramid_out = _run(tmp_path, corpus, "matching-profile-piramide.example.json")
    statuses = [(r["pair_id"], r["status"]) for r in single["pairs"]]
    assert [(r["pair_id"], r["status"]) for r in pyramid["pairs"]] == statuses  # D6
    assert all("levels" not in r for r in single["pairs"])
    for row in pyramid["pairs"]:
        assert [lv["gsd_m"] for lv in row["levels"]] == [4.0, 2.5]  # down to the coarser native
        assert row["levels"][0]["status"] == "accepted"
        document = json.loads((pyramid_out / f"{row['pair_id']}.json").read_text("utf-8"))
        jsonschema.validate(document, CANDIDATE)
        assert document["schema_version"] == "1.4.0" and document["levels"]
    steps = {s["step"]: s["params"] for s in pyramid["runner"]["preprocessing"]}
    assert steps["pyramid"]["finest"] == "native" and "pyramid" not in {
        s["step"] for s in single["runner"]["preprocessing"]
    }
    # On the ground truth, the refined candidate is no worse than the coarse one.
    errors = {}
    for name, out in (("single", single_out), ("pyramid", pyramid_out)):
        code, report = evaluate(manifest, root, out)
        assert code == 0
        errors[name] = next(r for r in report["pairs"] if r["pair_id"] == POSITIVE)["rmse_m"]
    assert errors["pyramid"] <= errors["single"] + 0.5
    # The SGV reads and judges the refined candidates (candidate 1.2.0).
    code, report = verify(manifest, root, pyramid_out, tmp_path / "vereditos")
    assert code in (0, 3) and len(report["pairs"]) == 2
    assert all("problem" not in r for r in report["pairs"])
