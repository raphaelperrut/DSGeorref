"""The FailureDiagnostic 2.0.0 (BC-012, EPIC-030 Lote 2, REQ-EPIC-038).

A diagnostic is a failure told in the taxonomy's words: the stable code, its stage and
category, where it came from, what happened, the evidence that proves it (every field the
taxonomy names, and nothing else), probable causes, whether and how it may be retried and
the safe actions (`remediations`). It is built only from a taxonomy entry, so a failure
the taxonomy does not know is refused (fail closed), and it always states the taxonomy
version it was told in. `parse_diagnostic` checks a document against the taxonomy.
"""

from collections.abc import Mapping
from typing import Any

from ..taxonomy import Entry, Taxonomy, TaxonomyError

DIAGNOSTIC_SCHEMA_VERSION = "2.0.0"
KEYS = (
    "schema_version",
    "taxonomy_version",
    "code",
    "stage",
    "category",
    "source",
    "summary",
    "evidence",
    "probable_causes",
    "retryability",
    "remediations",
)


def _from(taxonomy: Taxonomy, entry: Entry, evidence: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(evidence, Mapping) or set(evidence) != set(entry.evidence):
        expected = ", ".join(entry.evidence)
        raise TaxonomyError(f"{entry.code}: a evidência traz exatamente {expected}")
    return {
        "schema_version": DIAGNOSTIC_SCHEMA_VERSION,
        "taxonomy_version": taxonomy.version,
        "code": entry.code,
        "stage": entry.stage,
        "category": entry.category,
        "source": {"context": entry.source[0], "code": entry.source[1]},
        "summary": entry.summary,
        "evidence": dict(evidence),
        "probable_causes": list(entry.probable_causes),
        "retryability": entry.retryability,
        "remediations": list(entry.actions),
    }


def diagnose(
    taxonomy: Taxonomy, context: str, code: str, evidence: Mapping[str, Any]
) -> dict[str, Any]:
    """The diagnostic of a failure a bounded context emitted with `code`."""
    entry = taxonomy.of(context, code)
    if entry is None:
        raise TaxonomyError(f"falha sem entrada na taxonomia {taxonomy.version}: {context}:{code}")
    return _from(taxonomy, entry, evidence)


def parse_diagnostic(document: Any, taxonomy: Taxonomy) -> dict[str, Any]:
    """A stored diagnostic, checked against the taxonomy it claims: same version, a known
    code, and every field as the taxonomy states it."""
    if not isinstance(document, Mapping) or set(document) != set(KEYS):
        raise TaxonomyError(f"diagnóstico: chaves devem ser exatamente {', '.join(KEYS)}")
    if document["schema_version"] != DIAGNOSTIC_SCHEMA_VERSION:
        raise TaxonomyError(f"diagnóstico: schema_version deve ser {DIAGNOSTIC_SCHEMA_VERSION}")
    if document["taxonomy_version"] != taxonomy.version:
        raise TaxonomyError("diagnóstico: contado em outra versão da taxonomia")
    entry = taxonomy.entry(str(document["code"]))
    if entry is None:
        raise TaxonomyError(f"diagnóstico: código desconhecido: {document['code']}")
    expected = _from(taxonomy, entry, document["evidence"])
    if dict(document) != expected:
        raise TaxonomyError(f"diagnóstico: {entry.code} diverge da taxonomia")
    return expected
