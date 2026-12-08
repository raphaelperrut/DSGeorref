"""EPIC-030 Lote 3: the per-image results of a real georef-run, from end to end
(REQ-EPIC-037): georef-run, georef-verify, georef-provenance, then georef-results."""

import csv
import io
import json
from pathlib import Path

import jsonschema
import pytest
from conftest import NEGATIVE, POSITIVE, ROOT, build_corpus, matching_profile, run

SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
CONTRACT = ROOT / "contracts/contexts/result_reporting/geo/resultados-por-imagem"
OUTPUT = ROOT / "contracts/contexts/georeferencing/geo/saida-cog/examples"
RESULT = json.loads((CONTRACT / "image-result.schema.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory, pair) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("resultados")
    manifest, root = build_corpus(base, pair)
    folders = {k: base / k for k in ("candidatos", "vereditos", "proveniencia")}
    common = [str(manifest), "--root", str(root)]
    profile = str(matching_profile(base))
    pairs = ["--pair", POSITIVE, "--pair", NEGATIVE]
    assert run(*common, "--profile", profile, "--out", str(folders["candidatos"]), *pairs)[0] == 0
    verify = ["--candidates", str(folders["candidatos"]), "--out", str(folders["vereditos"])]
    sgv = ["--sgv-profile", str(SGV / "examples/sgv-profile.example.json")]
    assert run(*common, *verify, *sgv, command="georef-verify")[0] == 0
    provenance = [
        str(manifest),
        "--candidates",
        str(folders["candidatos"]),
        "--verdicts",
        str(folders["vereditos"]),
        "--out",
        str(folders["proveniencia"]),
    ]
    assert run(*provenance, command="georef-provenance")[0] == 0
    return {"manifest": manifest, "root": root, **folders}


def results(ran: dict[str, Path], out: Path, *extra: str) -> tuple[int, dict]:
    return run(
        str(ran["manifest"]),
        "--candidates",
        str(ran["candidatos"]),
        "--verdicts",
        str(ran["vereditos"]),
        "--provenance",
        str(ran["proveniencia"] / "provenance"),
        "--out",
        str(out),
        "--root",
        str(ran["root"]),
        *extra,
        command="georef-results",
    )


def test_one_result_per_image_of_the_run(tmp_path: Path, ran) -> None:
    code, report = results(ran, tmp_path)
    assert code == 0 and report["summary"]["images"] == 1
    assert report["controls_not_reported"] == 1  # the negative pair is a control
    document = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    (result,) = document["results"]
    jsonschema.validate(result, RESULT)
    assert result["attempt"] == POSITIVE and result["status"] != "cancelled"
    assert result["image"]["relative_path"] == "alvos/faixa-a-alvo-1.tif"
    assert (result["image"]["name"], result["image"]["directory"]) == (
        "faixa-a-alvo-1.tif",
        "alvos",
    )
    assert result["lineage"]["candidate_sha256"] and result["lineage"]["provenance_sha256"]
    assert result["lineage"]["render_provenance_sha256"] is None  # not rendered here
    verdict = json.loads((ran["vereditos"] / f"{POSITIVE}.json").read_text(encoding="utf-8"))
    assert result["lineage"]["candidate_sha256"] == verdict["candidate_sha256"]
    assert (result["status"] == "rejected") == (verdict["verdict"] == "rejected")
    rows = list(csv.DictReader(io.StringIO((tmp_path / "results.csv").read_text("utf-8"))))
    assert [(r["image_id"], r["status"]) for r in rows] == [("faixa-a-alvo-1", result["status"])]


def test_a_changed_image_is_input_unavailable(tmp_path: Path, ran) -> None:
    image = ran["root"] / "alvos/faixa-a-alvo-1.tif"
    original = image.read_bytes()
    try:
        image.write_bytes(original + b"\0")
        code, _ = results(ran, tmp_path)
    finally:
        image.write_bytes(original)
    (result,) = json.loads((tmp_path / "results.json").read_text("utf-8"))["results"]
    assert code == 0 and result["status"] == "failed"
    assert result["diagnostic"]["code"] == "input.unavailable"


def test_the_render_enters_the_lineage_of_the_accepted_image(tmp_path: Path, ran) -> None:
    """EPIC-044 Lote 3: with --renders, an accepted image's lineage names the provenance of
    the render that made its COGs (ImageResult 1.1.0)."""
    profile = json.loads((OUTPUT / "output-profile.example.json").read_text("utf-8"))
    profile["cog"].update(block_px=256, overview_min_px=128)
    (tmp_path / "saida.json").write_text(json.dumps(profile), encoding="utf-8")
    render = [
        str(ran["manifest"]),
        "--candidates",
        str(ran["candidatos"]),
        "--verdicts",
        str(ran["vereditos"]),
        "--output-profile",
        str(tmp_path / "saida.json"),
        "--out",
        str(tmp_path / "cogs"),
        "--root",
        str(ran["root"]),
    ]
    code, rendered = run(*render, command="georef-render")
    assert code == 0, rendered
    code, _ = results(ran, tmp_path / "resultados", "--renders", str(tmp_path / "cogs"))
    (result,) = json.loads((tmp_path / "resultados/results.json").read_text("utf-8"))["results"]
    assert code == 0 and result["status"] == "accepted"
    assert result["lineage"]["render_provenance_sha256"] == rendered["provenance"][POSITIVE]
