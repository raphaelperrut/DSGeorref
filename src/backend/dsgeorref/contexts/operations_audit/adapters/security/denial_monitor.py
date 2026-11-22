"""Denial-burst monitor (T22): run periodically; exit 2 means alerts, 1 means it could not check.

    DSGEOREF_IDENTITY_DSN=... python -m \
        dsgeorref.contexts.operations_audit.adapters.security.denial_monitor

Alerts are JSON lines on stdout (rule, severity, key, counts); no credentials or
request content are read. See docs/05-operations/RUNBOOK_DENIAL_BURST.md.
"""

import json
import os
import sys
from importlib import import_module
from pathlib import Path
from typing import Any

from dsgeorref.contexts.operations_audit.application.security.denial_bursts import (
    Rules,
    evaluate,
)

RULES = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/operations_audit/sec"
    / "threat-model-validado-scanning-e-testes-ofensivos/detection-rules.json"
)
_IDENTITY_STORE = "dsgeorref.contexts.identity_access.adapters.local_identity.postgres"
_ADMIN = (
    "dsgeorref.contexts.identity_access.adapters."
    "limites-idempotencia-audit-log-e-controles-administrat.runtime"
)


def check(dsn: str, rules_path: Path = RULES) -> list[dict[str, Any]]:
    rules = Rules.load(json.loads(rules_path.read_text(encoding="utf-8")))
    uow = import_module(_IDENTITY_STORE).PostgresUnitOfWork(dsn)
    with uow() as store:
        counts = import_module(_ADMIN).denial_counts(store, rules.window_seconds)
    return evaluate(counts, rules)


def main(environ: dict[str, str] | None = None, rules_path: Path = RULES) -> int:
    env = os.environ if environ is None else environ
    try:
        alerts = check(env["DSGEOREF_IDENTITY_DSN"], rules_path)
    except Exception:
        # Any failure means the check did not happen.
        # Fail closed and say nothing that could carry connection details.
        print("denial monitor: check failed", file=sys.stderr)
        return 1
    for alert in alerts:
        print(json.dumps(alert, sort_keys=True))
    return 2 if alerts else 0


if __name__ == "__main__":
    sys.exit(main())
