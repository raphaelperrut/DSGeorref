"""EPIC-030 Lote 2: FailureDiagnostic 2.0.0 (REQ-EPIC-038). Every failure the system emits
is told in the versioned taxonomy's words: stage, evidence, probable causes, retryability
and safe actions, read from the documents each bounded context publishes."""

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.result_reporting.adapters.taxonomy.loading import (
    load_taxonomy,
    official_taxonomy,
)
from dsgeorref.contexts.result_reporting.domain import diagnostics as dx
from dsgeorref.contexts.result_reporting.domain.taxonomy import TaxonomyError, parse_taxonomy

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SCHEMA = json.loads((ROOT / "contracts/domain/failure-diagnostic.schema.json").read_text("utf-8"))
CONTRACTS = ROOT / "contracts/contexts"
TAXONOMY = official_taxonomy()
Doc = dict[str, Any]


def _example(relative: str) -> Doc:
    return json.loads((CONTRACTS / relative).read_text(encoding="utf-8"))


def _valid(diagnostic: Doc) -> Doc:
    jsonschema.validate(diagnostic, SCHEMA)
    assert dx.parse_diagnostic(json.loads(json.dumps(diagnostic)), TAXONOMY) == diagnostic
    return diagnostic


def _rejected_verdict() -> Doc:
    verdict = _example(
        "geometric_quality/geo/strong-geometric-verifier/examples/sgv-verdict.example.json"
    )
    verdict.update(verdict="rejected", failure_class="insufficient_evidence")
    verdict["hard_gates"][0].update(passed=False)
    return verdict


def test_failure_taxonomy_evidence_remediation_versioning() -> None:
    """REQ-EPIC-038 canonical test."""
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    # A failed homography candidate (BC-006), as published.
    failed = _example(
        "georeferencing/geo/correspondencias-e-homografia/examples/"
        "homography-candidate-failed.example.json"
    )
    matching = _valid(dx.from_candidate(TAXONOMY, failed))
    assert matching["code"] == "matching.too_few_correspondences"
    assert matching["stage"] == "matching" and matching["category"] == "geometry"
    assert matching["evidence"] == {
        "counts": failed["correspondences"],
        "detail": failed["failure"]["detail"],
    }
    assert matching["retryability"] == "new_attempt" and matching["probable_causes"]
    assert "choose_other_reference" in matching["remediations"]
    assert matching["taxonomy_version"] == TAXONOMY.version
    # An SGV rejection (BC-007): the failed hard gates are the evidence. Review is no failure.
    verification = _valid(dx.from_verdict(TAXONOMY, _rejected_verdict()))
    assert verification["code"] == "verification.insufficient_evidence"
    assert [g["passed"] for g in verification["evidence"]["hard_gates"]] == [False]
    assert "review_manually" in verification["remediations"]
    reviewable = _example(
        "geometric_quality/geo/strong-geometric-verifier/examples/sgv-verdict.example.json"
    )
    assert dx.from_verdict(TAXONOMY, reviewable) is None
    # A refused search target (BC-005), a gateway refusal (BC-005) and a job failure (BC-010).
    candidates = _example(
        "reference_discovery/geo/busca-provavel/examples/reference-candidate-set.example.json"
    )
    target = dict(candidates["targets"][0], status="refused", candidates=[])
    target["refusal"] = {"code": "sheet_not_found", "detail": "MI 9999 não existe"}
    assert _valid(dx.from_search_target(TAXONOMY, target))["remediations"] == [
        "provide_sheet_prior"
    ]
    assert dx.from_search_target(TAXONOMY, candidates["targets"][0]) is None
    paid = _valid(
        dx.from_gateway_refusal(TAXONOMY, "paid_blocked", "classe paga", [{"step": "decide"}])
    )
    assert (paid["code"], paid["retryability"]) == ("acquisition.paid_blocked", "never")
    timeout = _valid(dx.from_job_failure(TAXONOMY, "transient", "stage_timeout", 2))
    assert (timeout["retryability"], timeout["remediations"]) == ("auto_retry", ["retry_later"])
    # Versioning: a diagnostic states its taxonomy version, and is read only against it.
    newer = json.loads((ROOT / "infra/diagnostics/failure-taxonomy.json").read_text("utf-8"))
    newer["taxonomy_version"] = "1.1.0"
    with pytest.raises(TaxonomyError, match="outra versão da taxonomia"):
        dx.parse_diagnostic(matching, parse_taxonomy(newer))
    # Safe actions only: a remediation outside the vocabulary is refused, by schema and domain.
    relaxed = copy.deepcopy(matching)
    relaxed["remediations"].append("lower_threshold")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(relaxed, SCHEMA)
    with pytest.raises(TaxonomyError, match="diverge da taxonomia"):
        dx.parse_diagnostic(relaxed, TAXONOMY)


def test_every_taxonomy_entry_makes_a_valid_diagnostic() -> None:
    for entry in TAXONOMY.entries:
        evidence = {name: f"valor de {name}" for name in entry.evidence}
        diagnostic = _valid(dx.diagnose(TAXONOMY, *entry.source, evidence))
        assert diagnostic["remediations"] == list(entry.actions)


def test_a_failure_the_taxonomy_does_not_know_is_refused() -> None:
    with pytest.raises(TaxonomyError, match="sem entrada na taxonomia"):
        dx.diagnose(TAXONOMY, "BC-006", "blurred", {"counts": {}, "detail": "x"})
    with pytest.raises(TaxonomyError, match="a evidência traz exatamente counts, detail"):
        dx.diagnose(TAXONOMY, "BC-006", "no_overlap", {"detail": "x"})
    with pytest.raises(TaxonomyError, match="taxonomia ilegível"):
        load_taxonomy(ROOT / "infra/diagnostics/nao-existe.json")


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("schema_version", "1.0.0", "schema_version"),
        ("code", "matching.blurred", "código desconhecido"),
        ("retryability", "auto_retry", "diverge da taxonomia"),
        ("summary", "outra coisa", "diverge da taxonomia"),
    ],
)
def test_a_tampered_diagnostic_is_refused(key: str, value: Any, message: str) -> None:
    failed = _example(
        "georeferencing/geo/correspondencias-e-homografia/examples/"
        "homography-candidate-failed.example.json"
    )
    diagnostic = {**dx.from_candidate(TAXONOMY, failed), key: value}
    with pytest.raises(TaxonomyError, match=message):
        dx.parse_diagnostic(diagnostic, TAXONOMY)
