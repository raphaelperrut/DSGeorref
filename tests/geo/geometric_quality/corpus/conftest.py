"""Shared inputs of the corpus tests: the example candidate's results on the three splits
(development, validation and blind) and the gate 2.0 run on the contract's examples."""

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.geometric_quality.domain import corpus

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
Doc = dict[str, Any]


def example(name: str) -> Doc:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


def file_sha(name: str) -> str:
    return hashlib.sha256((CONTRACT / name).read_bytes()).hexdigest()


def results() -> list[Doc]:
    """The example candidate on development, validation and the blind split."""
    blind = example("examples/benchmark-result.example.json")

    def result(split: str, outcomes: list[Doc]) -> Doc:
        return {**copy.deepcopy(blind), "split": split, "outcomes": outcomes}

    development = result(
        "development",
        [
            {"pair_id": "faixa-a-par-1", "verdict": "accepted", "rmse_m": 8.0},
            {"pair_id": "faixa-a-par-2", "verdict": "abstained"},
        ],
    )
    validation = result(
        "validation_protected",
        [
            {"pair_id": "faixa-b-par-1", "verdict": "accepted", "rmse_m": 10.0},
            {"pair_id": "faixa-b-par-2", "verdict": "rejected"},
            {"pair_id": "faixa-b-negativo-facil", "verdict": "rejected"},
        ],
    )
    return [development, validation, blind]


def evidence(baseline: Doc | None = None, sentinels: Doc | None = None) -> corpus.Evidence:
    """The example sentinel set and baseline, with the SHA-256 of their files; a document
    passed here replaces the file's (its SHA-256 stays the file's, so a pin breaks)."""
    chosen = example("examples/benchmark-baseline.example.json") if baseline is None else baseline
    return corpus.Evidence(
        corpus.parse_sentinels(sentinels or example("examples/sentinel-set.example.json")),
        file_sha("examples/sentinel-set.example.json"),
        chosen,
        file_sha("examples/benchmark-baseline.example.json"),
    )


def gate(
    manifest: corpus.Manifest,
    documents: list[Doc],
    profile: Doc,
    proof: corpus.Evidence | None = None,
) -> Doc:
    parsed = [corpus.parse_result(d) for d in documents]
    return corpus.decide(manifest, parsed, corpus.parse_profile(profile), proof or evidence())
