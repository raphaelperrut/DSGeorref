"""The persistent audit of outbound connections (EPIC-058 Lote 4, REQ-OFF-001, ADR-052).

`AuditLog(path)` appends one JSON line per request the gateway decides on (search page or
download): when, the policy and its mode, the provider, the action, the URL redacted (no
credentials, no query string), the outcome (`done` or the refusal code) and, for a
download, the SHA-256 and size. Nothing is ever rewritten or removed from the file. The
connected mode reaches any public host, so it is only accepted together with an audit log
(`require_audit`); offline and restricted may write one too.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ...domain.sources import EgressPolicy, SourceError
from .addresses import redacted


@dataclass(frozen=True)
class AuditLog:
    path: Path

    def record(self, policy: EgressPolicy, **event: Any) -> None:
        line = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "policy": policy.policy_id,
            "mode": policy.mode,
            **event,
        }
        if isinstance(line.get("url"), str):
            line["url"] = redacted(line["url"])
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")


def require_audit(policy: EgressPolicy, audit: AuditLog | None) -> None:
    if policy.mode == "connected" and audit is None:
        raise SourceError("o modo connected exige um registro de auditoria (--audit)")
