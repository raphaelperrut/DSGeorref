"""EPIC-021 Lote 4: the promotion gate (REQ-FS1-010) is multidimensional and fail-closed."""

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.geometric_quality.domain import corpus

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
AST10 = ROOT / "infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json"
Doc = dict[str, Any]


def _json(name: str) -> Doc:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


MANIFEST = corpus.validate(corpus.parse(_json("examples/corpus-manifest.example.json")))
RESULT = _json("examples/benchmark-result.example.json")
PROFILE = _json("examples/promotion-profile.example.json")


def _decide(result: Doc, profile: Doc, manifest: corpus.Manifest = MANIFEST) -> dict[str, Any]:
    return corpus.decide(manifest, corpus.parse_result(result), corpus.parse_profile(profile))


def _outcome(result: Doc, pair_id: str) -> Doc:
    return next(o for o in result["outcomes"] if o["pair_id"] == pair_id)


def test_examples_follow_their_schemas_and_promote() -> None:
    for schema, example in (
        ("benchmark-result.schema.json", RESULT),
        ("promotion-profile.schema.json", PROFILE),
    ):
        document = _json(schema)
        jsonschema.Draft202012Validator.check_schema(document)
        jsonschema.validate(example, document)
    decision = _decide(RESULT, PROFILE)
    assert decision["decision"] == corpus.PROMOTE and decision["failed"] == []
    assert decision["contaminated"] is True  # the example's holdout was seen before
    assert [d["dimension"] for d in decision["dimensions"]] == [
        "contaminacao",
        "negativos",
        "falso_aceite",
        "aceite_fora_tolerancia",
        "aceite_positivo",
    ]
    assert decision["corpus_digest"] == MANIFEST.digest


def _accept_negative(result: Doc, profile: Doc) -> None:
    _outcome(result, "cena-c-negativo-dificil").update(verdict="accepted")


def _beyond_tolerance(result: Doc, profile: Doc) -> None:
    """An accept beyond tolerance also lowers the rate of good accepts; zero that floor to
    see this dimension alone."""
    _outcome(result, "cena-c-par-2")["rmse_m"] = 41.0
    profile["limits"]["positive_accept_rate_min"] = 0.0


def _lose_one_stratum(result: Doc, profile: Doc) -> None:
    """Total 0.5 meets the floor, but terrain=plano drops to 0: the stratum decides."""
    _outcome(result, "cena-c-par-2").update(verdict="abstained")
    _outcome(result, "cena-c-par-2").pop("rmse_m")


def _forbid_contamination(result: Doc, profile: Doc) -> None:
    profile["allow_contamination"] = False


def _require_easy(result: Doc, profile: Doc) -> None:
    profile["limits"]["negative_classes_required"] = ["easy", "hard"]


DIMENSIONS: dict[str, Callable[[Doc, Doc], None]] = {
    "falso_aceite": _accept_negative,
    "aceite_fora_tolerancia": _beyond_tolerance,
    "aceite_positivo": _lose_one_stratum,
    "contaminacao": _forbid_contamination,
    "negativos": _require_easy,
}


@pytest.mark.parametrize("dimension", sorted(DIMENSIONS))
def test_each_dimension_alone_rejects(dimension: str) -> None:
    result, profile = copy.deepcopy(RESULT), copy.deepcopy(PROFILE)
    DIMENSIONS[dimension](result, profile)
    decision = _decide(result, profile)
    assert decision["decision"] == corpus.REJECT and decision["failed"] == [dimension]


def test_a_gain_elsewhere_never_compensates_a_false_accept() -> None:
    result, profile = copy.deepcopy(RESULT), copy.deepcopy(PROFILE)
    _accept_negative(result, profile)
    for outcome in result["outcomes"]:
        if "rmse_m" in outcome:
            outcome["rmse_m"] = 0.0
    profile["limits"]["positive_accept_rate_min"] = 0.0
    assert _decide(result, profile)["failed"] == ["falso_aceite"]


def _other_corpus(result: Doc, profile: Doc) -> None:
    result["corpus_digest"] = "e" * 64


def _other_split(result: Doc, profile: Doc) -> None:
    profile["deciding_split"] = "validation_protected"


def _missing_pair(result: Doc, profile: Doc) -> None:
    result["outcomes"].pop()


def _repeated_pair(result: Doc, profile: Doc) -> None:
    result["outcomes"].append(copy.deepcopy(result["outcomes"][0]))


def _foreign_pair(result: Doc, profile: Doc) -> None:
    result["outcomes"].append({"pair_id": "faixa-a-par-1", "verdict": "rejected"})


def _accepted_without_rmse(result: Doc, profile: Doc) -> None:
    _outcome(result, "cena-c-par-1").pop("rmse_m")


INTEGRITY: dict[str, tuple[Callable[[Doc, Doc], None], str]] = {
    "other_corpus": (_other_corpus, "não é deste corpus"),
    "other_split": (_other_split, "o perfil decide por"),
    "missing_pair": (_missing_pair, "par sem resultado"),
    "repeated_pair": (_repeated_pair, "par repetido"),
    "foreign_pair": (_foreign_pair, "par fora da partição"),
    "accepted_without_rmse": (_accepted_without_rmse, "sem rmse_m"),
}


@pytest.mark.parametrize("case", sorted(INTEGRITY))
def test_an_unsound_result_is_rejected_before_any_dimension(case: str) -> None:
    result, profile = copy.deepcopy(RESULT), copy.deepcopy(PROFILE)
    change, message = INTEGRITY[case]
    change(result, profile)
    decision = _decide(result, profile)
    assert decision["decision"] == corpus.REJECT and decision["dimensions"] == []
    assert any(message in p for p in decision["problems"]), decision["problems"]


@pytest.mark.parametrize(
    ("target", "path", "value"),
    [
        ("profile", "limits.false_accepts_max", 1),
        ("profile", "deciding_split", "development"),
        ("profile", "limits.positive_accept_rate_min", 1.5),
        ("profile", "limits.negative_classes_required", []),
        ("profile", "limits.out_of_tolerance_accepts_max", 0.5),
        ("profile", "allow_contamination", "sim"),
        ("profile", "schema_version", "2.0.0"),
        ("result", "split", "teste"),
        ("result", "corpus_digest", "ABC"),
        ("result", "outcomes.0.verdict", "talvez"),
        ("result", "outcomes.0.rmse_m", -1),
    ],
)
def test_malformed_inputs_fail_closed_in_domain_and_schema(
    target: str, path: str, value: Any
) -> None:
    document = copy.deepcopy(PROFILE if target == "profile" else RESULT)
    *keys, last = path.split(".")
    node: Any = document
    for key in keys:
        node = node[int(key)] if key.isdigit() else node[key]
    node[int(last) if last.isdigit() else last] = value
    parse = corpus.parse_profile if target == "profile" else corpus.parse_result
    with pytest.raises(corpus.CorpusError):
        parse(document)
    schema = _json(
        f"{'promotion-profile' if target == 'profile' else 'benchmark-result'}.schema.json"
    )
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, schema)


def test_ast10_holdout_is_contaminated_so_promotion_needs_an_explicit_allowance() -> None:
    """Corpus v1 (Lote 3): its holdout went through the spike, and the gate says so."""
    manifest = corpus.validate(corpus.parse(json.loads(AST10.read_text(encoding="utf-8"))))
    holdout = [p for p in manifest.pairs if p.target_asset_id.startswith("ast10-81")]
    result = {
        "schema_version": "1.0.0",
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "candidate": {"name": "sintetico", "version": "0", "sha256": "a" * 64},
        "split": "holdout_blind",
        "outcomes": [
            {"pair_id": p.pair_id, "verdict": "accepted", "rmse_m": 30.0}
            if p.kind == "positive"
            else {"pair_id": p.pair_id, "verdict": "rejected"}
            for p in holdout
        ],
    }
    profile = copy.deepcopy(PROFILE)
    profile["allow_contamination"] = False
    profile["limits"]["negative_classes_required"] = ["easy", "hard"]
    assert _decide(result, profile, manifest)["failed"] == ["contaminacao"]
    profile["allow_contamination"] = True
    decision = _decide(result, profile, manifest)
    assert decision["decision"] == corpus.PROMOTE and decision["contaminated"] is True
