"""EPIC-021 Lote 4 and EPIC-028 Lote 3: the promotion gate 2.0 (REQ-FS1-010, REQ-SRG-003)
is multidimensional, stratified, aware of uncertainty and fail-closed; no dimension, and
no global average, compensates another."""

import copy
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from conftest import ROOT, evidence, example, file_sha, gate, results
from dsgeorref_geo.contexts.geometric_quality.domain import corpus

AST10 = ROOT / "infra/benchmarks/corpora/ast10-mi1991"
Doc = dict[str, Any]
MANIFEST = corpus.validate(corpus.parse(example("examples/corpus-manifest.example.json")))
PROFILE = example("examples/promotion-profile.example.json")
DIMENSION_ORDER = [
    "contaminacao",
    "negativos",
    "falso_aceite",
    "aceite_fora_tolerancia",
    "amostra",
    "aceite_positivo",
    "nao_regressao",
    "sentinelas",
]


def _decide(documents: list[Doc], profile: Doc, proof: corpus.Evidence | None = None) -> Doc:
    return gate(MANIFEST, documents, profile, proof)


def _outcome(result: Doc, pair_id: str) -> Doc:
    return next(o for o in result["outcomes"] if o["pair_id"] == pair_id)


def test_multidimensional_promotion_gate_stratified_budgets_uncertainty_and_no_hard_gate_compensation() -> (  # noqa: E501
    None
):
    """REQ-SRG-003 canonical test."""
    jsonschema.Draft202012Validator.check_schema(example("promotion-profile.schema.json"))
    jsonschema.validate(PROFILE, example("promotion-profile.schema.json"))
    decision = _decide(results(), PROFILE)
    assert decision["decision"] == corpus.PROMOTE and decision["problems"] == []
    assert [d["dimension"] for d in decision["dimensions"]] == DIMENSION_ORDER
    assert decision["contaminated"] is True  # the example's holdout was seen before
    assert decision["baseline"]["sha256"] == file_sha("examples/benchmark-baseline.example.json")
    # Uncertainty: 2 of 2 is a rate of 1.0 whose Wilson lower bound (95%) is about 0.34.
    rates = next(d for d in decision["dimensions"] if d["dimension"] == "aceite_positivo")
    assert rates["observed"]["total"] == {"n": 2, "rate": 1.0, "lower": 0.3424}
    profile = copy.deepcopy(PROFILE)
    profile["limits"]["positive_accept_rate_min"] = 0.5
    assert _decide(results(), profile)["failed"] == ["aceite_positivo"]
    # Stratified budget: one positive per terrain is too little evidence for a minimum of 2.
    profile = copy.deepcopy(PROFILE)
    profile["limits"]["min_positives_per_stratum"] = 2
    sample = _decide(results(), profile)
    assert sample["failed"] == ["amostra"]
    assert sample["dimensions"][4]["observed"]["terrain=plano"] == 1
    # No compensation: perfect geometry everywhere does not buy back one false accept, one
    # lost stratum, one regression or one broken sentinel.
    for breaks, failed in (
        (_accept_negative, "falso_aceite"),
        (_break_sentinel, "sentinelas"),
    ):
        documents, profile = results(), copy.deepcopy(PROFILE)
        breaks(documents, profile)
        for outcome in documents[2]["outcomes"]:
            if "rmse_m" in outcome:
                outcome["rmse_m"] = 0.0
        assert _decide(documents, profile)["failed"] == [failed]


def _accept_negative(documents: list[Doc], profile: Doc) -> None:
    _outcome(documents[2], "cena-c-negativo-dificil").update(verdict="accepted")


def _beyond_tolerance(documents: list[Doc], profile: Doc) -> None:
    """An accept beyond tolerance also lowers the rates; zero the floor and widen the
    margin to see this dimension alone."""
    _outcome(documents[2], "cena-c-par-2")["rmse_m"] = 41.0
    profile["limits"]["positive_accept_rate_min"] = 0.0
    profile["limits"]["regression_margin"] = 1.0


def _lose_one_stratum(documents: list[Doc], profile: Doc) -> None:
    """The total lower bound still meets the floor, but terrain=plano drops to 0."""
    profile["limits"]["positive_accept_rate_min"] = 0.05
    profile["limits"]["regression_margin"] = 1.0
    _outcome(documents[2], "cena-c-par-2").update(verdict="abstained")
    _outcome(documents[2], "cena-c-par-2").pop("rmse_m")


def _regress(documents: list[Doc], profile: Doc) -> None:
    """Below the baseline in terrain=plano, though no floor is broken."""
    profile["limits"]["positive_accept_rate_min"] = 0.0
    _outcome(documents[2], "cena-c-par-2").update(verdict="rejected")
    _outcome(documents[2], "cena-c-par-2").pop("rmse_m")


def _small_sample(documents: list[Doc], profile: Doc) -> None:
    profile["limits"]["min_positives_per_stratum"] = 2


def _break_sentinel(documents: list[Doc], profile: Doc) -> None:
    _outcome(documents[0], "faixa-a-par-1").update(verdict="rejected")
    _outcome(documents[0], "faixa-a-par-1").pop("rmse_m")


def _forbid_contamination(documents: list[Doc], profile: Doc) -> None:
    profile["allow_contamination"] = False


def _require_easy(documents: list[Doc], profile: Doc) -> None:
    profile["limits"]["negative_classes_required"] = ["easy", "hard"]


DIMENSIONS: dict[str, Callable[[list[Doc], Doc], None]] = {
    "falso_aceite": _accept_negative,
    "aceite_fora_tolerancia": _beyond_tolerance,
    "aceite_positivo": _lose_one_stratum,
    "contaminacao": _forbid_contamination,
    "negativos": _require_easy,
    "amostra": _small_sample,
    "nao_regressao": _regress,
    "sentinelas": _break_sentinel,
}


@pytest.mark.parametrize("dimension", sorted(DIMENSIONS))
def test_each_dimension_alone_rejects(dimension: str) -> None:
    documents, profile = results(), copy.deepcopy(PROFILE)
    DIMENSIONS[dimension](documents, profile)
    decision = _decide(documents, profile)
    assert decision["decision"] == corpus.REJECT and decision["failed"] == [dimension]


def test_a_first_promotion_names_no_baseline() -> None:
    profile = {**copy.deepcopy(PROFILE), "baseline": None}
    proof = evidence()
    first = corpus.Evidence(proof.sentinels, proof.sentinels_sha256)
    decision = _decide(results(), profile, first)
    assert decision["decision"] == corpus.PROMOTE and decision["baseline"] is None
    regression = next(d for d in decision["dimensions"] if d["dimension"] == "nao_regressao")
    assert regression["observed"] is None
    assert "não nomeia baseline" in _decide(results(), profile)["problems"][0]


def _drop(index: int) -> Callable[[list[Doc], Doc], None]:
    return lambda documents, profile: documents.pop(index) and None


def _corrupt(path: str, value: Any) -> Callable[[list[Doc], Doc], None]:
    def change(documents: list[Doc], profile: Doc) -> None:
        *keys, last = path.split(".")
        node: Any = documents
        for key in keys:
            node = node[int(key)] if key.isdigit() else node[key]
        node[int(last) if last.isdigit() else last] = value

    return change


def _pin(field: str, key: str) -> Callable[[list[Doc], Doc], None]:
    return lambda documents, profile: profile[field].update({key: "e" * 64})


INTEGRITY: dict[str, tuple[Callable[[list[Doc], Doc], None], str]] = {
    "other_corpus": (_corrupt("2.corpus_digest", "e" * 64), "não é deste corpus"),
    "no_deciding_result": (_drop(2), "exatamente um resultado de holdout_blind"),
    "missing_pair": (lambda d, p: d[2]["outcomes"].pop() and None, "par sem resultado"),
    "repeated_split": (lambda d, p: d.append(copy.deepcopy(d[2])), "partição repetida"),
    "other_candidate": (_corrupt("0.candidate.version", "9"), "candidatos diferentes"),
    "accepted_without_rmse": (_corrupt("2.outcomes.0.rmse_m", None), "sem rmse_m"),
    "sentinel_without_verdict": (_drop(1), "sentinela sem resultado: faixa-b-negativo"),
    "sentinels_not_pinned": (_pin("sentinels", "sha256"), "sentinelas não são as que"),
    "baseline_not_pinned": (_pin("baseline", "sha256"), "baseline não é o que"),
}


@pytest.mark.parametrize("case", sorted(INTEGRITY))
def test_unsound_evidence_is_rejected_before_any_dimension(case: str) -> None:
    documents, profile = results(), copy.deepcopy(PROFILE)
    change, message = INTEGRITY[case]
    change(documents, profile)
    if case == "accepted_without_rmse":
        documents[2]["outcomes"][0].pop("rmse_m")
    decision = _decide(documents, profile)
    assert decision["decision"] == corpus.REJECT and decision["dimensions"] == []
    assert any(message in p for p in decision["problems"]), decision["problems"]


def test_the_baseline_must_have_the_deciding_layer_and_this_corpus() -> None:
    baseline = example("examples/benchmark-baseline.example.json")
    baseline["layers"].pop("holdout_blind")
    baseline["corpus_digest"] = "e" * 64
    problems = _decide(results(), PROFILE, evidence(baseline=baseline))["problems"]
    assert "o baseline é de outro corpus" in problems
    assert "o baseline não tem a camada holdout_blind" in problems


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("limits.false_accepts_max", 1),
        ("deciding_split", "development"),
        ("limits.positive_accept_rate_min", 1.5),
        ("limits.negative_classes_required", []),
        ("limits.out_of_tolerance_accepts_max", 0.5),
        ("limits.min_positives_per_stratum", 0),
        ("limits.confidence", 0.8),
        ("limits.regression_margin", 2),
        ("allow_contamination", "sim"),
        ("schema_version", "1.0.0"),
        ("baseline.sha256", "ABC"),
        ("sentinels.sha256", "ABC"),
    ],
)
def test_malformed_profiles_fail_closed_in_domain_and_schema(path: str, value: Any) -> None:
    document = copy.deepcopy(PROFILE)
    *keys, last = path.split(".")
    node: Any = document
    for key in keys:
        node = node[key]
    node[last] = value
    with pytest.raises(corpus.CorpusError):
        corpus.parse_profile(document)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, example("promotion-profile.schema.json"))


@pytest.mark.parametrize(
    ("path", "value"),
    [("split", "teste"), ("corpus_digest", "ABC"), ("outcomes.0.verdict", "talvez")],
)
def test_malformed_results_fail_closed_in_domain_and_schema(path: str, value: Any) -> None:
    document = results()[2]
    *keys, last = path.split(".")
    node: Any = document
    for key in keys:
        node = node[int(key)] if key.isdigit() else node[key]
    node[int(last) if last.isdigit() else last] = value
    with pytest.raises(corpus.CorpusError):
        corpus.parse_result(document)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, example("benchmark-result.schema.json"))


def test_ast10_holdout_is_contaminated_so_promotion_needs_an_explicit_allowance() -> None:
    """Corpus v1: its holdout went through the spike #1127, and the gate says so. The
    sentinels come from the recorded development result (EPIC-028 Lote 2)."""
    manifest = corpus.validate(corpus.parse(_load(AST10 / "corpus-manifest.json")))
    development = _load(AST10 / "results/development-epic-024-classico-sgv.json")
    holdout = [p for p in manifest.pairs if p.target_asset_id.startswith("ast10-81")]
    result = {
        **{k: development[k] for k in ("schema_version", "corpus_id", "corpus_digest")},
        "candidate": development["candidate"],
        "split": "holdout_blind",
        "outcomes": [
            {"pair_id": p.pair_id, "verdict": "accepted", "rmse_m": 30.0}
            if p.kind == "positive"
            else {"pair_id": p.pair_id, "verdict": "rejected"}
            for p in holdout
        ],
    }
    sentinels = (AST10 / "sentinel-set.json").read_bytes()
    profile = copy.deepcopy(PROFILE)
    profile.update(baseline=None, allow_contamination=False)
    profile["sentinels"] = {
        "set_version": "1.0.0",
        "sha256": hashlib.sha256(sentinels).hexdigest(),
    }
    profile["limits"]["negative_classes_required"] = ["easy", "hard"]
    proof = corpus.Evidence(
        corpus.parse_sentinels(json.loads(sentinels)), profile["sentinels"]["sha256"]
    )
    decision = gate(manifest, [development, result], profile, proof)
    assert decision["failed"] == ["contaminacao"]
    profile["allow_contamination"] = True
    decision = gate(manifest, [development, result], profile, proof)
    assert decision["decision"] == corpus.PROMOTE and decision["contaminated"] is True


def _load(path: Path) -> Doc:
    return json.loads(path.read_text(encoding="utf-8"))
