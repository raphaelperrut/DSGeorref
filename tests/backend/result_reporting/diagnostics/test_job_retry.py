"""EPIC-030 Lote 2 (REQ-EPIC-016): the jobs retry by themselves only what the failure
taxonomy calls a technical transient failure."""

from dsgeorref.contexts.job_orchestration.adapters.jobs.retrying import taxonomy_classifier
from dsgeorref.contexts.result_reporting.adapters.taxonomy.loading import official_taxonomy

CLASSIFY = taxonomy_classifier(official_taxonomy())


def test_only_the_taxonomy_s_transient_codes_retry_by_themselves() -> None:
    for code in (
        "stage_timeout",
        "handler_crashed",
        "execution.stage_timeout",
        "acquisition.timeout",
    ):
        assert CLASSIFY("transient", code) == "transient"
    for code in (
        "too_few_correspondences",  # a scientific failure, even called transient
        "matching.no_overlap",
        "verification.inaccurate_fit",
        "invalid_result",  # a permanent technical failure
        "codigo_inventado",  # unknown: fail closed
    ):
        assert CLASSIFY("transient", code) == "permanent"
    assert CLASSIFY("permanent", "stage_timeout") == "permanent"  # never upgraded
    assert CLASSIFY("poison", "unknown_kind") == "poison"
