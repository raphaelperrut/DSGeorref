"""Which job failures may retry by themselves (EPIC-030 Lote 2, REQ-EPIC-016, ADR-038).

The BC-012 failure taxonomy (Published Language) decides, not the handler: a failure the
handler calls transient retries automatically only when its code (the code BC-010 emits,
or a taxonomy code) is `auto_retry` in the taxonomy. A scientific failure, a permanent
technical failure or a code the taxonomy does not know fails without an automatic retry;
only a new versioned attempt can change its outcome, never the same spec run again with a
relaxed SGV. Permanent and poison failures are never upgraded.
"""

from collections.abc import Callable

from dsgeorref.contexts.result_reporting.domain.taxonomy import Taxonomy


def taxonomy_classifier(taxonomy: Taxonomy) -> Callable[[str, str], str]:
    def classify(failure_class: str, code: str) -> str:
        if failure_class != "transient":
            return failure_class
        entry = taxonomy.of("BC-010", code) or taxonomy.entry(code)
        return "transient" if entry and entry.retryability == "auto_retry" else "permanent"

    return classify
