"""EPIC-028 Lote 2 (REQ-SRG-001): scientific baselines are versioned, stratified and kept
in separate layers: development, sentinels and the blind promotion set."""

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.commands import corpus_baseline_file
from dsgeorref_geo.contexts.geometric_quality.domain import corpus

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
Doc = dict[str, Any]
IDENTITY = {
    "baseline_id": "pipeline-classico",
    "baseline_version": "1.0.0",
    "created": "2026-12-07",
}


def _json(name: str) -> Doc:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


MANIFEST = corpus.validate(corpus.parse(_json("examples/corpus-manifest.example.json")))
SENTINELS = _json("examples/sentinel-set.example.json")
BLIND = _json("examples/benchmark-result.example.json")


def _result(split: str, outcomes: list[Doc]) -> Doc:
    return {**copy.deepcopy(BLIND), "split": split, "outcomes": outcomes}


def results() -> list[Doc]:
    """The example candidate on the three splits: development, validation and blind."""
    development = _result(
        "development",
        [
            {"pair_id": "faixa-a-par-1", "verdict": "accepted", "rmse_m": 8.0},
            {"pair_id": "faixa-a-par-2", "verdict": "abstained"},
        ],
    )
    validation = _result(
        "validation_protected",
        [
            {"pair_id": "faixa-b-par-1", "verdict": "accepted", "rmse_m": 10.0},
            {"pair_id": "faixa-b-par-2", "verdict": "rejected"},
            {"pair_id": "faixa-b-negativo-facil", "verdict": "rejected"},
        ],
    )
    return [development, validation, copy.deepcopy(BLIND)]


def _baseline(sentinels: Doc = SENTINELS, documents: list[Doc] | None = None) -> Doc:
    parsed = corpus.parse_sentinels(sentinels)
    return corpus.baseline(
        MANIFEST, parsed, results() if documents is None else documents, IDENTITY
    )


def test_layered_versioned_stratified_scientific_baselines_sentinels_and_blind_promotion_set(
    tmp_path: Path,
) -> None:
    """REQ-SRG-001 canonical test."""
    document = _baseline()
    for schema, example in (
        ("sentinel-set.schema.json", SENTINELS),
        ("benchmark-baseline.schema.json", document),
    ):
        jsonschema.Draft202012Validator.check_schema(_json(schema))
        jsonschema.validate(example, _json(schema))
    assert document == _json("examples/benchmark-baseline.example.json")
    # Layered: one layer per split, the sentinels apart, never counted twice.
    assert list(document["layers"]) == ["development", "validation_protected", "holdout_blind"]
    development = document["layers"]["development"]["strata"]
    assert development["total"]["positives"] == 1  # faixa-a-par-1 is a sentinel
    assert document["layers"]["validation_protected"]["strata"]["total"]["negatives"] == 0
    sentinels = document["sentinels"]
    assert (sentinels["total"], sentinels["held"], sentinels["broken"]) == (2, 2, [])
    assert sentinels["set_sha256"] == corpus.digest(SENTINELS)
    # Stratified: every declared value, even with no pair in the layer.
    blind = document["layers"]["holdout_blind"]
    assert blind["contamination"] is not None  # the example's holdout was seen before
    assert blind["strata"]["decade=1980"]["accepted_rmse_m"] == [12.5, 20.0]
    assert blind["strata"]["decade=1960"]["positives"] == 0
    assert blind["result_sha256"] == corpus.digest(BLIND)
    # Versioned: written once, never overwritten.
    paths = _write(tmp_path, results())
    report, code = corpus_baseline_file(MANIFEST_PATH, _options(tmp_path, paths))
    assert code == 0 and report["layers"] == [
        "development",
        "holdout_blind",
        "validation_protected",
    ]
    written = tmp_path / "baselines/pipeline-classico-1.0.0.json"
    assert report["sha256"] == hashlib.sha256(written.read_bytes()).hexdigest()
    assert json.loads(written.read_text(encoding="utf-8")) == document
    before = written.read_bytes()
    report, code = corpus_baseline_file(MANIFEST_PATH, _options(tmp_path, paths))
    assert code == 3 and "imutável" in report["problems"][0]
    assert written.read_bytes() == before
    newer = corpus_baseline_file(MANIFEST_PATH, _options(tmp_path, paths, version="1.1.0"))
    assert newer[1] == 0 and (tmp_path / "baselines/pipeline-classico-1.1.0.json").is_file()


MANIFEST_PATH = CONTRACT / "examples/corpus-manifest.example.json"


def _write(folder: Path, documents: list[Doc]) -> list[Path]:
    paths = []
    for document in documents:
        path = folder / f"result-{document['split']}.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        paths.append(path)
    return paths


def _options(folder: Path, paths: list[Path], version: str = "1.0.0") -> Doc:
    return {
        **IDENTITY,
        "baseline_version": version,
        "sentinels": CONTRACT / "examples/sentinel-set.example.json",
        "results": paths,
        "out": folder / "baselines",
    }


def test_a_broken_sentinel_is_recorded_not_hidden() -> None:
    documents = results()
    documents[0]["outcomes"][0].update(verdict="rejected")
    document = _baseline(documents=documents)
    assert document["sentinels"]["broken"] == ["faixa-a-par-1"]
    assert document["sentinels"]["held"] == 1


def _refused(sentinels: Doc | None = None, documents: list[Doc] | None = None) -> str:
    with pytest.raises(corpus.CorpusError) as error:
        _baseline(SENTINELS if sentinels is None else sentinels, documents)
    return str(error.value)


def test_a_sentinel_never_lives_in_the_blind_set() -> None:
    sentinels = copy.deepcopy(SENTINELS)
    sentinels["sentinels"].append(
        {"pair_id": "cena-c-negativo-dificil", "expect": "rejected", "reason": "x"}
    )
    assert "partição cega" in _refused(sentinels)


def test_a_sentinel_expects_what_its_kind_allows() -> None:
    sentinels = copy.deepcopy(SENTINELS)
    sentinels["sentinels"][1]["expect"] = "accepted"
    assert "só pode esperar rejected" in _refused(sentinels)


def test_sentinels_and_results_are_bound_to_the_corpus_digest() -> None:
    sentinels = {**SENTINELS, "corpus_digest": "0" * 64}
    assert "não são deste corpus" in _refused(sentinels)
    documents = results()
    documents[2]["corpus_digest"] = "0" * 64
    assert "não é deste corpus" in _refused(documents=documents)


def test_every_result_covers_its_split_once_and_is_of_one_candidate() -> None:
    documents = results()
    documents[1]["outcomes"].pop()
    assert "par sem resultado: faixa-b-negativo-facil" in _refused(documents=documents)
    documents = results()
    documents.append(copy.deepcopy(BLIND))
    assert "partição repetida: holdout_blind" in _refused(documents=documents)
    documents = results()
    documents[0]["candidate"] = {**documents[0]["candidate"], "version": "0.2.0"}
    assert "candidatos diferentes" in _refused(documents=documents)


def test_every_sentinel_needs_a_verdict() -> None:
    message = _refused(documents=results()[::2])  # development and blind only
    assert "sentinela sem resultado: faixa-b-negativo-facil (validation_protected)" in message


def test_the_identity_is_checked() -> None:
    parsed = corpus.parse_sentinels(SENTINELS)
    for key, value in (
        ("baseline_version", "1.0"),
        ("created", "07/12/2026"),
        ("baseline_id", "X"),
    ):
        with pytest.raises(corpus.CorpusError):
            corpus.baseline(MANIFEST, parsed, results(), {**IDENTITY, key: value})
