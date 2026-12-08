"""EPIC-030 Lote 3: ImageResult 1.0.0 and its export (REQ-EPIC-037). Every image of the
lot has one result, success or failure, with its name, relative directory and path,
status, the diagnostic of a failure and its lineage, exported to JSON and CSV."""

import copy
import csv
import io
import json
import shutil
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from conftest import CONTRACTS, IMAGES, PROBLEM, canonical, write
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref.contexts.result_reporting.adapters.results.command import results_file
from dsgeorref.contexts.result_reporting.adapters.taxonomy.loading import official_taxonomy
from dsgeorref.contexts.result_reporting.domain import results as rs

CONTRACT = CONTRACTS / "result_reporting/geo/resultados-por-imagem"
RESULT = json.loads((CONTRACT / "image-result.schema.json").read_text(encoding="utf-8"))
EXPORT = json.loads((CONTRACT / "image-results.schema.json").read_text(encoding="utf-8"))
TAXONOMY = official_taxonomy()
Doc = dict[str, Any]


def _export(ran: dict[str, Path], out: Path, root: Path | None = None) -> tuple[Doc, int]:
    folders = (ran["candidatos"], ran["vereditos"], ran["prov"])
    return results_file(ran["manifest"], folders, out, root or ran["root"], {})


def _valid(document: Doc) -> Doc:
    jsonschema.validate(document, EXPORT)
    for item in document["results"]:
        jsonschema.validate(item, RESULT)
        assert rs.parse_result(json.loads(json.dumps(item)), TAXONOMY) == item
    return document


def test_success_failure_name_relative_path_exports(tmp_path: Path, ran) -> None:
    """REQ-EPIC-037 canonical test: one result per image of the lot, success or failure."""
    for schema in (RESULT, EXPORT):
        jsonschema.Draft202012Validator.check_schema(schema)
    report, code = _export(ran, tmp_path / "saida")
    # f1 is told apart (exit 3), and the rest of the lot is exported all the same.
    assert code == 3 and not report["ok"] and report["controls_not_reported"] == 1
    assert report["problems"] == [
        f"f1-positivo: problema da rodada sem código na taxonomia: {PROBLEM}"
    ]
    document = _valid(json.loads((tmp_path / "saida/results.json").read_text("utf-8")))
    by_id = {r["image"]["id"]: r for r in document["results"]}
    (apart,) = document["unreported"]
    assert apart["image"]["relative_path"] == "fotos/f1.tif" and PROBLEM in apart["problem"]
    every = {*by_id, apart["image"]["id"]}
    assert every == {p.removesuffix("-positivo") for p in IMAGES}  # every image, once
    assert document["summary"] == {
        "images": 7,
        "accepted": 1,
        "reviewable": 1,
        "rejected": 1,
        "failed": 3,
        "cancelled": 0,
        "unreported": 1,
    }
    # Name, relative directory and relative path, as registered.
    assert by_id["a1"]["image"] | {"sha256": None} == {
        "id": "a1",
        "name": "a1.tif",
        "directory": "fotos/faixa-a",
        "relative_path": "fotos/faixa-a/a1.tif",
        "sha256": None,
    }
    assert (by_id["c1"]["image"]["name"], by_id["c1"]["image"]["directory"]) == ("c1.tif", "")
    # Success: judged by the SGV, no diagnostic, full lineage.
    candidate = json.loads((ran["candidatos"] / "a1-positivo.json").read_text("utf-8"))
    assert by_id["a1"]["status"] == "accepted" and by_id["a1"]["diagnostic"] is None
    assert by_id["a1"]["lineage"]["candidate_sha256"] == canonical(candidate)
    assert by_id["a1"]["attempt"] == "a1-positivo"
    assert by_id["a2"]["status"] == "reviewable" and by_id["a2"]["diagnostic"] is None
    # Failures, in the taxonomy's words.
    assert by_id["b1"]["diagnostic"]["code"] == "verification.insufficient_evidence"
    assert by_id["c1"]["status"] == "failed"
    assert by_id["c1"]["diagnostic"]["code"] == "matching.too_few_correspondences"
    assert all(by_id[i]["lineage"]["provenance_sha256"] for i in ("a1", "a2", "b1", "c1"))
    for missing, words in (("d1", "arquivo ausente"), ("e1", "SHA-256 diferente")):
        failure = by_id[missing]
        assert failure["status"] == "failed" and failure["lineage"] == rs.NO_LINEAGE
        assert failure["diagnostic"]["code"] == "input.unavailable"
        assert words in failure["diagnostic"]["evidence"]["detail"]
        assert failure["diagnostic"]["remediations"] == ["check_input_file"]
    # The CSV: the same images, in the same order, flat.
    rows = list(csv.DictReader(io.StringIO((tmp_path / "saida/results.csv").read_text("utf-8"))))
    assert tuple(rows[0]) == rs.CSV_COLUMNS
    paths = [r["relative_path"] for r in rows]
    assert paths == sorted(paths) and len(rows) == 7
    statuses = {i: by_id[i]["status"] for i in by_id} | {"f1": "unreported"}
    assert {r["image_id"]: r["status"] for r in rows} == statuses
    f1 = next(r for r in rows if r["image_id"] == "f1")
    assert PROBLEM in f1["problem"] and f1["code"] == "" and f1["attempt"] == "f1-positivo"
    e1 = next(r for r in rows if r["image_id"] == "e1")
    assert e1["name"] == "'=e1.tif" and e1["code"] == "input.unavailable"  # never a formula


def test_the_cli_command_writes_the_export(tmp_path: Path, ran) -> None:
    out, err = io.StringIO(), io.StringIO()
    argv = [
        "ops",
        "georef-results",
        str(ran["manifest"]),
        "--candidates",
        str(ran["candidatos"]),
        "--verdicts",
        str(ran["vereditos"]),
        "--provenance",
        str(ran["prov"]),
        "--out",
        str(tmp_path / "saida"),
    ]
    env = {"DSGEOREF_LANGUAGE": "pt-BR", "TESTE_ROOT": str(ran["root"])}
    assert main.main(argv, env, out, err) == 3  # written, with f1 apart
    assert json.loads(out.getvalue())["summary"]["images"] == 7
    assert (tmp_path / "saida/results.csv").is_file()
    assert main.main(argv, {"DSGEOREF_LANGUAGE": "pt-BR"}, io.StringIO(), err) == 1  # no root


def test_without_problems_the_exit_is_0(tmp_path: Path, ran) -> None:
    summary = json.loads((ran["candidatos"] / "run.json").read_text("utf-8"))
    summary["pairs"] = [r for r in summary["pairs"] if r["pair_id"] != "f1-positivo"]
    write(ran["candidatos"] / "run.json", summary)
    verify = json.loads((ran["vereditos"] / "verify.json").read_text("utf-8"))
    write(ran["vereditos"] / "verify.json", {**verify, "pairs": summary["pairs"]})
    report, code = _export(ran, tmp_path / "saida")
    assert code == 0 and report["ok"] and report["problems"] == []
    document = _valid(json.loads((tmp_path / "saida/results.json").read_text("utf-8")))
    assert document["unreported"] == [] and document["summary"]["images"] == 6


def test_the_run_file_check_becomes_input_unavailable(tmp_path: Path, ran) -> None:
    summary = json.loads((ran["candidatos"] / "run.json").read_text("utf-8"))
    row = next(r for r in summary["pairs"] if r["pair_id"] == "a2-positivo")
    row["problem"] = "arquivo ausente ou com SHA-256 diferente do manifesto"
    write(ran["candidatos"] / "run.json", summary)
    assert _export(ran, tmp_path / "saida")[1] == 3  # f1 stays apart
    document = json.loads((tmp_path / "saida/results.json").read_text("utf-8"))
    a2 = next(r for r in document["results"] if r["image"]["id"] == "a2")
    assert a2["status"] == "failed" and a2["diagnostic"]["code"] == "input.unavailable"


@pytest.mark.parametrize("tamper", ["candidate", "provenance_item", "provenance_image"])
def test_broken_lineage_puts_only_that_image_apart(tmp_path: Path, ran, tamper: str) -> None:
    if tamper == "candidate":
        path = ran["candidatos"] / "a1-positivo.json"
        document = json.loads(path.read_text("utf-8"))
        document["homography"][0][2] += 1.0
        write(path, document)
    else:
        path = ran["prov"] / "georef-manifest-b1-positivo.json"
        document = json.loads(path.read_text("utf-8"))
        if tamper == "provenance_item":
            document["artifact_set"]["items"][0]["sha256"] = "0" * 64
        else:
            document["inputs"][0]["sha256"] = "0" * 64
        write(path, document)
    report, code = _export(ran, tmp_path / "saida")
    assert code == 3 and len(report["problems"]) == 2  # this image and f1
    document = _valid(json.loads((tmp_path / "saida/results.json").read_text("utf-8")))
    apart = {u["image"]["id"] for u in document["unreported"]}
    assert apart == {"f1", "a1" if tamper == "candidate" else "b1"}
    assert len(document["results"]) == 5  # the rest of the lot goes on


def test_unusable_inputs(tmp_path: Path, ran) -> None:
    other = tmp_path / "outro"
    shutil.copytree(ran["vereditos"], other)
    summary = json.loads((other / "verify.json").read_text("utf-8"))
    summary["corpus_digest"] = "0" * 64
    write(other / "verify.json", summary)
    assert _export({**ran, "vereditos": other}, tmp_path / "a")[1] == 1
    assert _export(ran, tmp_path / "b", root=tmp_path / "nada")[1] == 1
    manifest = json.loads(ran["manifest"].read_text("utf-8"))
    (tmp_path / "fora").mkdir()
    (ran["root"] / "atalho").symlink_to(tmp_path / "fora")  # a path that leaves the root
    manifest["assets"][0]["path"] = "atalho/a1.tif"
    write(ran["manifest"], manifest)
    for folder in ("candidatos", "vereditos"):
        name = "run.json" if folder == "candidatos" else "verify.json"
        summary = json.loads((ran[folder] / name).read_text("utf-8"))
        summary["corpus_digest"] = canonical(manifest)
        write(ran[folder] / name, summary)
    report, code = _export(ran, tmp_path / "c")
    assert code == 1 and "fora da raiz" in report["problems"][0]


def _one(status: str, diagnostic: Doc | None, lineage: Doc) -> Doc:
    image = rs.image("x", "dir/x.tif", "a" * 64)
    return rs.result(image, status, "x-positivo", diagnostic, lineage)


def from_verdict_like() -> Doc:
    """A verification diagnostic, as a rejection carries."""
    return rs.unavailable(TAXONOMY, "x") | {"stage": "verification"}


def test_status_invariants() -> None:
    full = {"candidate_sha256": "b" * 64, "provenance_sha256": "c" * 64}
    full["render_provenance_sha256"] = None
    rendered = {**full, "render_provenance_sha256": "d" * 64}
    accepted = _one("accepted", None, rendered)  # 1.1.0: an accepted image may be rendered
    jsonschema.validate(accepted, RESULT)
    verdict = from_verdict_like()
    missing = rs.unavailable(TAXONOMY, "arquivo ausente: dir/x.tif")
    _one("failed", missing, rs.NO_LINEAGE)
    for status, diagnostic, lineage in (
        ("accepted", None, rs.NO_LINEAGE),  # a success must say where it came from
        ("accepted", missing, full),  # a success has no diagnostic
        ("rejected", missing, full),  # a rejection is told by the SGV
        ("failed", None, rs.NO_LINEAGE),  # a failure is always explained
        ("cancelled", None, full),  # nothing ran, nothing to trace
        ("reviewable", None, rendered),  # only an accepted image is ever rendered
        ("rejected", verdict, rendered),
        ("lost", None, full),
    ):
        with pytest.raises(rs.ResultError):
            _one(status, diagnostic, lineage)
    for path in ("/abs/x.tif", "../x.tif", "a//x.tif", "a\\x.tif", "C:/x.tif", "./x.tif"):
        with pytest.raises(rs.ResultError):
            rs.image("x", path, "a" * 64)
    cancelled = rs.result(rs.image("x", "x.tif", "a" * 64), "cancelled", None, None, rs.NO_LINEAGE)
    jsonschema.validate(cancelled, RESULT)


def test_a_tampered_result_is_refused() -> None:
    result = _one("failed", rs.unavailable(TAXONOMY, "ausente"), rs.NO_LINEAGE)
    for change in (
        lambda r: r["image"].update(name="outro.tif"),
        lambda r: r.update(status="accepted"),
        lambda r: r["diagnostic"].update(retryability="auto_retry"),
        lambda r: r.update(extra=1),
    ):
        tampered = copy.deepcopy(result)
        change(tampered)
        with pytest.raises(rs.ResultError):
            rs.parse_result(tampered, TAXONOMY)


def test_decide_follows_the_candidate_and_the_verdict() -> None:
    assert rs.decide(False, "accepted", None) == "accepted"
    assert rs.decide(False, "reviewable", None) == "reviewable"
    assert rs.decide(False, "rejected", "inaccurate_fit") == "rejected"
    assert rs.decide(True, "rejected", "no_candidate") == "failed"
    for args in ((True, "rejected", "inaccurate_fit"), (False, "rejected", "no_candidate")):
        with pytest.raises(rs.ResultError):
            rs.decide(*args)
    with pytest.raises(rs.ResultError):
        rs.decide(False, "rejected", None)
    with pytest.raises(rs.ResultError):
        rs.export_document(
            "1.0.0", {}, [_one("failed", rs.unavailable(TAXONOMY, "x"), rs.NO_LINEAGE)] * 2
        )


def test_the_examples_are_what_the_command_exports(tmp_path: Path, ran) -> None:
    """The published examples are the export of the fixture run, valid and reproducible."""
    assert _export(ran, tmp_path)[1] == 3
    examples = CONTRACT / "examples"
    exported = json.loads((tmp_path / "results.json").read_text("utf-8"))
    published = _valid(json.loads((examples / "image-results.example.json").read_text("utf-8")))
    assert published == exported
    assert (examples / "image-results.example.csv").read_text("utf-8") == (
        tmp_path / "results.csv"
    ).read_text("utf-8")
    single = json.loads((examples / "image-result.example.json").read_text("utf-8"))
    jsonschema.validate(single, RESULT)
    assert single in exported["results"] and single["status"] == "rejected"
