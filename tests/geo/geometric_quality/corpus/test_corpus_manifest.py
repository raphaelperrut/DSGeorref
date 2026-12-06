"""EPIC-021 Lote 1: the corpus manifest contract and its domain invariants (fail-closed)."""

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.geometric_quality.domain import corpus

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
SCHEMA = json.loads((CONTRACT / "corpus-manifest.schema.json").read_text(encoding="utf-8"))
EXAMPLE = json.loads(
    (CONTRACT / "examples/corpus-manifest.example.json").read_text(encoding="utf-8")
)
DOMAIN = ROOT / "src/geo/dsgeorref_geo/contexts/geometric_quality/domain/corpus"
Doc = dict[str, Any]


def _doc() -> Doc:
    return copy.deepcopy(EXAMPLE)


def _violations(document: Doc) -> list[str]:
    return corpus.violations(corpus.parse(document))


def _asset(document: Doc, asset_id: str) -> Doc:
    return next(a for a in document["assets"] if a["asset_id"] == asset_id)


def _pair(document: Doc, pair_id: str) -> Doc:
    return next(p for p in document["pairs"] if p["pair_id"] == pair_id)


def test_example_is_valid_for_schema_and_domain() -> None:
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    jsonschema.validate(EXAMPLE, SCHEMA)
    manifest = corpus.validate(corpus.parse(EXAMPLE))
    assert manifest.corpus_id == "corpus-exemplo"
    assert manifest.digest == corpus.digest(EXAMPLE)


def test_digest_is_canonical_and_tracks_content() -> None:
    reordered = json.loads(json.dumps(EXAMPLE, sort_keys=True))
    assert corpus.digest(reordered) == corpus.digest(EXAMPLE)
    changed = _doc()
    changed["assets"][0]["bytes"] += 1
    assert corpus.digest(changed) != corpus.digest(EXAMPLE)
    assert corpus.canonical(EXAMPLE) == corpus.canonical(reordered)


def test_report_counts_splits_strata_gaps_and_contamination() -> None:
    report = corpus.report(corpus.parse(EXAMPLE))
    assert report == corpus.report(corpus.parse(_doc()))
    assert report["corpus_digest"] == corpus.digest(EXAMPLE)
    assert report["splits"]["validation_protected"]["pairs"] == {"negative_easy": 1, "positive": 2}
    assert report["splits"]["holdout_blind"]["pairs"] == {"negative_hard": 1, "positive": 2}
    assert report["splits"]["holdout_blind"]["strata"]["decade"] == {"1980": 3}
    assert report["splits"]["holdout_blind"]["contamination"].startswith("Exemplo")
    assert report["splits"]["development"]["contamination"] is None
    assert report["gaps"] == ["decade=2020"]


def _set(path: str, value: Any) -> Callable[[Doc], None]:
    def change(document: Doc) -> None:
        *keys, last = path.split(".")
        target: Any = document
        for key in keys:
            target = target[int(key)] if key.isdigit() else target[key]
        target[last] = value

    return change


def _append(path: str, value: Any) -> Callable[[Doc], None]:
    def change(document: Doc) -> None:
        target: Any = document
        for key in path.split("."):
            target = target[int(key)] if key.isdigit() else target[key]
        target.append(copy.deepcopy(value) if isinstance(value, dict) else value)

    return change


def _pop(path: str) -> Callable[[Doc], None]:
    def change(document: Doc) -> None:
        *keys, last = path.split(".")
        target: Any = document
        for key in keys:
            target = target[int(key)] if key.isdigit() else target[key]
        target.pop(last)

    return change


STRUCTURAL = {
    "schema_version": _set("schema_version", "2.0.0"),
    "in_repository": _set("storage.in_repository", True),
    "missing_field": _pop("assets.0.sha256"),
    "bool_is_not_int": _set("assets.0.bytes", True),
    "split_missing": _pop("splits.holdout_blind"),
}


@pytest.mark.parametrize("case", sorted(STRUCTURAL))
def test_parse_fails_closed(case: str) -> None:
    document = _doc()
    STRUCTURAL[case](document)
    with pytest.raises(corpus.CorpusError):
        corpus.parse(document)


def _no_negatives(document: Doc) -> None:
    document["pairs"] = [p for p in document["pairs"] if p["kind"] == "positive"]


def _development_without_positive(document: Doc) -> None:
    for pair in document["pairs"][:2]:
        pair.update(kind="negative", negative_class="easy")
        pair.pop("gcp_set_id")


INVARIANTS: dict[str, tuple[Callable[[Doc], None], str]] = {
    "duplicate_asset": (_append("assets", EXAMPLE["assets"][0]), "asset duplicado"),
    "parent_path": (_set("assets.0.path", "../fora/foto.tif"), "relativo"),
    "absolute_path": (_set("assets.1.path", "/dados/ref.tif"), "relativo"),
    "drive_path": (_set("gcp_sets.0.path", "E:/AST10/gabarito.json"), "relativo"),
    "bad_hash": (_set("assets.0.sha256", "ABC"), "sha256 inválido"),
    "same_path": (_set("assets.2.path", "alvos/faixa-a-alvo-1.tif"), "caminho duplicado"),
    "unknown_source": (_set("assets.0.source_id", "sem-fonte"), "source inexistente"),
    "unknown_kind": (_set("sources.0.kind", "drone"), "kind desconhecido"),
    "blank_rights": (_set("sources.0.rights.owner", " "), "licença e titular"),
    "undeclared_decade": (_set("assets.0.decade", 1950), "não declarada"),
    "roles_swapped": (_set("pairs.0.target_asset_id", "faixa-a-ref-1"), "papéis certos"),
    "decade_mismatch": (_set("pairs.0.strata.decade", 1980), "difere da década"),
    "positive_without_truth": (_pop("pairs.0.gcp_set_id"), "sem gabarito"),
    "truth_of_other_pair": (_set("pairs.0.gcp_set_id", "faixa-a-gabarito-2"), "de outro par"),
    "negative_with_truth": (_set("pairs.6.gcp_set_id", "faixa-a-gabarito-1"), "não pode ter"),
    "negative_without_class": (_pop("pairs.6.negative_class"), "classe easy ou hard"),
    "unknown_kind_of_pair": (_set("pairs.0.kind", "talvez"), "classe easy ou hard"),
    "undeclared_stratum": (_set("pairs.0.strata.terrain", "montanhoso"), "não declarado"),
    "no_negatives": (_no_negatives, "pelo menos um par negativo"),
    "group_in_two_splits": (
        _append("splits.development.leakage_groups", "faixa-b"),
        "mais de uma partição",
    ),
    "target_without_group": (_pop("assets.0.leakage_group"), "sem leakage_group"),
    "group_without_target": (
        _append("splits.development.leakage_groups", "faixa-z"),
        "não tem alvo",
    ),
    "split_without_positive": (_development_without_positive, "sem par positivo"),
}


@pytest.mark.parametrize("case", sorted(INVARIANTS))
def test_invariants_fail_closed(case: str) -> None:
    document = _doc()
    change, message = INVARIANTS[case]
    change(document)
    found = _violations(document)
    assert any(message in item for item in found), found
    with pytest.raises(corpus.CorpusError, match=re.escape(message)):
        corpus.validate(corpus.parse(document))


@pytest.mark.parametrize(
    "change",
    [
        _set("assets.0.path", "../fora/foto.tif"),
        _set("assets.0.decade", 1965),
        _set("pairs.6.gcp_set_id", "faixa-a-gabarito-1"),
        _pop("pairs.0.gcp_set_id"),
        _set("splits.leakage_key", "pair_id"),
        _set("storage.in_repository", True),
    ],
)
def test_schema_rejects_what_it_can_express(change: Callable[[Doc], None]) -> None:
    document = _doc()
    change(document)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, SCHEMA)


def test_decade_is_data_never_a_constant_req_scp_001() -> None:
    """REQ-SCP-001: no decade or year is hard-coded in the corpus domain."""
    for source in DOMAIN.glob("*.py"):
        text = source.read_text(encoding="utf-8")
        assert not re.search(r"\b(1[89]|2[0-9])[0-9]{2}\b", text), source.name
    other = _doc()
    for asset in other["assets"]:
        if asset["decade"] == 1960:
            asset["decade"] = 1970
    for pair in other["pairs"]:
        if pair["strata"]["decade"] == 1960:
            pair["strata"]["decade"] = 1970
    other["strata"]["decade"] = [1970, 1980, 2020]
    assert corpus.violations(corpus.parse(other)) == []
    assert _asset(other, "faixa-a-alvo-1")["decade"] == 1970
    assert _pair(other, "faixa-a-par-1")["strata"]["decade"] == 1970
