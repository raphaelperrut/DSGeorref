"""`dsgeorref ops source-fetch CATALOG --policy POLICY [--asset ID --quarantine DIR]
[--max-downloads N] [--max-bytes N] [--audit FILE]` (EPIC-027 Lote 3): the source gateway
by hand. `--audit` appends every download decided to a JSON-lines file (EPIC-058 Lote 4);
the connected mode requires it.

Without `--asset`, lists every offer of the static catalog with its availability under
the policy (no network). With `--asset`, downloads that offer through the gateway into
the quarantine folder, within the run's budget, and prints the record (with the rights
record of the asset class, EPIC-058) and its audit.
Exit 0 listed or downloaded; 3 refused (blocked, outside the policy, over budget or
failed on the network; nothing left in quarantine); 1 unusable catalog, policy or input.
"""

import json
import sys
from pathlib import Path
from typing import Any

from ...domain.sources import Budget, SourceError, parse_catalog, parse_policy
from .addresses import Refused
from .audit import AuditLog
from .gateway import CatalogProvider, SourceGateway
from .progress import Progress

OK, REFUSED, UNUSABLE = 0, 3, 1


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _progress(offer: Any) -> Progress:
    return Progress(offer.asset_id, sys.stderr)


def extras(options: dict[str, Any], gateway: bool = False) -> dict[str, Any]:
    """Keyword arguments for a provider or the gateway from a command's options: the
    resolver (tests), the audit log and, for the gateway of a download, its progress on
    stderr (EPIC-058 Lote 4)."""
    found: dict[str, Any] = {"resolver": options["resolver"]} if "resolver" in options else {}
    if options.get("audit"):
        found["audit"] = AuditLog(Path(options["audit"]))
    if gateway and options.get("asset"):
        found["progress"] = _progress
    return found


def source_fetch_file(
    catalog_path: Path, policy_path: Path, options: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: asset, quarantine, max_downloads, max_bytes, audit (and resolver, in
    tests)."""
    try:
        catalog, policy = parse_catalog(_read(catalog_path)), parse_policy(_read(policy_path))
        budget = Budget(
            options.get("max_downloads") or 1, options.get("max_bytes") or policy.limits.max_bytes
        )
        if options.get("asset") and not options.get("quarantine"):
            raise SourceError("--asset exige --quarantine")
        gateway = SourceGateway(
            policy,
            [CatalogProvider(catalog)],
            Path(options.get("quarantine") or "."),
            budget,
            **extras(options, gateway=True),
        )
    except (OSError, ValueError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    if not options.get("asset"):
        listed = [
            {"asset_id": o.asset_id, "class_id": o.class_id, "state": a.state, "reason": a.reason}
            for o, a in gateway.offers()
        ]
        return {"ok": True, "policy": policy.policy_id, "mode": policy.mode, "offers": listed}, OK
    offer = catalog.offers.get(options["asset"])
    if offer is None:
        return {"ok": False, "problems": [f"oferta desconhecida: {options['asset']}"]}, UNUSABLE
    try:
        download = gateway.download(offer)
    except Refused as refused:
        return {
            "ok": False,
            "refused": refused.code,
            "problems": [str(refused)],
            "audit": refused.audit,
        }, REFUSED
    return {
        "ok": True,
        "asset_id": offer.asset_id,
        "sha256": download.sha256,
        "bytes": download.size,
        "path": str(download.path),
        "rights": download.rights,
        "budget_left": {"downloads": budget.downloads, "bytes": budget.bytes},
        "audit": download.audit,
    }, OK
