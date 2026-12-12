"""EPIC-030 Lote 1: the versioned failure taxonomy (REQ-EPIC-038) covers every failure code
the system emits today, once, and never offers a way to relax quality."""

import ast
import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.result_reporting.domain import results as rs
from dsgeorref.contexts.result_reporting.domain import taxonomy as tx
from dsgeorref_geo.contexts.geometric_quality.domain.sgv.catalog import FAILURE_CLASSES
from dsgeorref_geo.contexts.georeferencing.domain.homography.candidate import FAILURES
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.addresses import REFUSALS
from dsgeorref_geo.contexts.reference_discovery.domain.search.candidates import (
    REFUSALS as SEARCH_REFUSALS,
)

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
OFFICIAL = ROOT / "infra/diagnostics/failure-taxonomy.json"
SCHEMA = ROOT / "contracts/contexts/result_reporting/geo/taxonomia-de-falhas"
JOBS = ROOT / "src/backend/dsgeorref/contexts/job_orchestration"
Doc = dict[str, Any]
DOCUMENT = json.loads(OFFICIAL.read_text(encoding="utf-8"))
TAXONOMY = tx.parse_taxonomy(DOCUMENT)


def job_failures() -> dict[str, set[str]]:
    """Every (code -> failure classes) the job code raises: TaskFailure(class, code),
    engine.fail(lease, class, code), and the lease that expires."""
    found: dict[str, set[str]] = {"lease_expired": {"lease_expired"}}
    for path in JOBS.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            args = [a.value for a in node.args if isinstance(a, ast.Constant)]
            literal = [a for a in node.args if isinstance(a, ast.Constant)]
            if name in ("TaskFailure", "fail") and len(literal) == 2 == len(args):
                found.setdefault(str(args[1]), set()).add(str(args[0]))
    return found


def emitted() -> dict[tuple[str, str], str]:
    """Every failure code each bounded context emits today, by origin."""
    origins = {("BC-005", c): "reference_search" for c in SEARCH_REFUSALS}
    origins |= {("BC-005", c): "acquisition" for c in REFUSALS}
    origins |= {("BC-006", c): "matching" for c in FAILURES}
    origins |= {("BC-007", c): "verification" for c in FAILURE_CLASSES}
    origins |= {("BC-010", c): "execution" for c in job_failures()}
    # The per-image results (Lote 3): an image file missing or changed since registered.
    missing = rs.unavailable(TAXONOMY, "arquivo ausente")["source"]
    origins[(missing["context"], missing["code"])] = "input"
    return origins


def test_every_emitted_failure_code_is_in_the_taxonomy_once() -> None:
    schema = json.loads((SCHEMA / "failure-taxonomy.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(DOCUMENT, schema)
    origins = emitted()
    assert len(origins) == 49
    for (context, code), stage in origins.items():
        entry = TAXONOMY.of(context, code)
        assert entry is not None, f"{context}:{code} fora da taxonomia"
        assert entry.stage == stage and entry.code == f"{stage}.{code}"
    mapped = {e.source for e in TAXONOMY.entries}
    assert mapped == set(origins)  # no entry for a code nobody emits


def test_the_job_retry_class_agrees_with_the_taxonomy() -> None:
    """REQ-EPIC-016 base: the jobs retry by themselves only what the taxonomy calls a
    technical transient failure; a permanent or poison failure is never auto-retried."""
    for code, classes in job_failures().items():
        entry = TAXONOMY.of("BC-010", code)
        assert entry is not None
        automatic = entry.retryability == "auto_retry"
        assert automatic == bool(classes & {"transient", "lease_expired"}), code
        assert not (automatic and classes & {"permanent", "poison"}), code


def test_no_action_relaxes_quality_and_science_never_retries_alone() -> None:
    assert not [a for a in tx.ACTIONS if any(w in a for w in ("threshold", "relax", "lower"))]
    for entry in TAXONOMY.entries:
        if entry.category in ("geometry", "quality", "reference", "input"):
            assert entry.retryability != "auto_retry", entry.code
        assert entry.summary and entry.probable_causes and entry.evidence and entry.actions
    sgv = [e for e in TAXONOMY.entries if e.stage == "verification"]
    assert {e.retryability for e in sgv} == {"new_attempt"}


def _refused(change: Any) -> str:
    document = copy.deepcopy(DOCUMENT)
    change(document)
    with pytest.raises(tx.TaxonomyError) as error:
        tx.parse_taxonomy(document)
    return str(error.value)


def _entry(document: Doc, code: str) -> Doc:
    return next(e for e in document["entries"] if e["code"] == code)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda d: _entry(d, "matching.no_overlap").update(retryability="auto_retry"),
            "só falha técnica transitória é refeita automaticamente",
        ),
        (
            lambda d: _entry(d, "acquisition.timeout").update(retryability="new_attempt"),
            "só falha técnica transitória é refeita automaticamente",
        ),
        (
            lambda d: _entry(d, "verification.inaccurate_fit")["actions"].append("retry_later"),
            "retry_later só vale para auto_retry",
        ),
        (
            lambda d: _entry(d, "verification.inaccurate_fit")["actions"].append("lower_threshold"),
            "actions usa só",
        ),
        (lambda d: d["entries"].append(copy.deepcopy(d["entries"][1])), "código repetido"),
        (
            lambda d: _entry(d, "matching.no_overlap").update(code="verification.no_overlap"),
            "começa pela etapa matching",
        ),
        (lambda d: _entry(d, "matching.no_overlap").update(evidence=[]), "evidence"),
        (lambda d: _entry(d, "matching.no_overlap").update(stage="output"), "stage usa só"),
        (lambda d: d.update(schema_version="2.0.0"), "schema_version"),
    ],
)
def test_a_broken_taxonomy_fails_closed(change: Any, message: str) -> None:
    assert message in _refused(change)


def _version(version: str, change: Any = None) -> tx.Taxonomy:
    document = copy.deepcopy(DOCUMENT)
    document["taxonomy_version"] = version
    if change is not None:
        change(document)
    return tx.parse_taxonomy(document)


def test_versions_never_drop_a_code_nor_change_its_meaning_silently() -> None:
    assert tx.version_violations(TAXONOMY, _version("1.1.1")) == []
    assert "não é posterior" in tx.version_violations(TAXONOMY, _version("1.1.0"))[0]
    gone = _version("2.0.0", lambda d: d["entries"].pop())
    assert any("código removido" in v for v in tx.version_violations(TAXONOMY, gone))
    retired = _version("1.1.1", lambda d: d["entries"][-1].update(deprecated=True))
    assert tx.version_violations(TAXONOMY, retired) == []
    moved = _version(
        "1.2.0", lambda d: _entry(d, "matching.no_overlap").update(category="reference")
    )
    assert any("significado mudou" in v for v in tx.version_violations(TAXONOMY, moved))
    assert (
        tx.version_violations(
            TAXONOMY,
            _version(
                "2.0.0", lambda d: _entry(d, "matching.no_overlap").update(category="reference")
            ),
        )
        == []
    )

    def added(document: Doc) -> None:
        extra = copy.deepcopy(_entry(document, "matching.no_overlap"))
        extra.update(code="matching.blurred", source={"context": "BC-006", "code": "blurred"})
        document["entries"].append(extra)

    assert any(
        "versão minor" in v for v in tx.version_violations(TAXONOMY, _version("1.1.1", added))
    )
    assert tx.version_violations(TAXONOMY, _version("1.2.0", added)) == []
