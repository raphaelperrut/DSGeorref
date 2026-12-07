"""FailureDiagnostic 2.0.0 of BC-012 (EPIC-030 Lote 2)."""

from .model import DIAGNOSTIC_SCHEMA_VERSION, diagnose, parse_diagnostic
from .sources import (
    from_candidate,
    from_gateway_refusal,
    from_job_failure,
    from_search_target,
    from_verdict,
)

__all__ = [
    "DIAGNOSTIC_SCHEMA_VERSION",
    "diagnose",
    "from_candidate",
    "from_gateway_refusal",
    "from_job_failure",
    "from_search_target",
    "from_verdict",
    "parse_diagnostic",
]
