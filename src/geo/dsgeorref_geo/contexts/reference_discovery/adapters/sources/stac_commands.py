"""`dsgeorref ops source-stac CONFIG --policy POLICY --bbox W S E N --datetime INTERVAL
[--asset ID --quarantine DIR] [--max-downloads N] [--max-bytes N] [--audit FILE]`
(EPIC-058 Lotes 3 and 4).

Searches the STAC collection the configuration names (stac-provider 1.0.0) over the area
(degrees) and the interval (RFC 3339, `start/end`), and lists each item with the
availability of its asset under the policy and the items skipped (an asset missing, a
CRS not accepted). With `--asset ID` (as listed: item/asset) downloads it through the
gateway, which also checks the CRS of the file. Search and download use the network only
as the policy allows: offline searches nothing. `--audit` appends every page and download
decided to a JSON-lines file; the connected mode requires it.
Exit 0 listed or downloaded; 3 refused (blocked, outside the policy, over budget, CRS,
failed on the network); 1 unusable configuration, policy or input.
"""

import json
from pathlib import Path
from typing import Any

from ...domain.sources import Budget, SourceError, parse_policy, parse_stac_config
from .addresses import Refused
from .audit import AuditLog
from .gateway import SourceGateway
from .stac import StacProvider

OK, REFUSED, UNUSABLE = 0, 3, 1


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _inputs(config_path: Path, policy_path: Path, options: dict[str, Any]) -> Any:
    config, policy = parse_stac_config(_read(config_path)), parse_policy(_read(policy_path))
    bbox = options["bbox"]
    if len(bbox) != 4 or not (bbox[0] < bbox[2] and bbox[1] < bbox[3]):
        raise SourceError("--bbox deve ser oeste sul leste norte, em graus")
    if options.get("asset") and not options.get("quarantine"):
        raise SourceError("--asset exige --quarantine")
    return config, policy


def _listing(found: Any, gateway: SourceGateway) -> dict[str, Any]:
    listed = []
    for item in found.items:
        verdict = gateway.availability(item.offer)
        listed.append(
            {
                "asset_id": item.offer.asset_id,
                "datetime": item.datetime,
                "bbox": list(item.bbox),
                "bytes": item.offer.size_bytes,
                "state": verdict.state,
                "reason": verdict.reason,
            }
        )
    return {"ok": True, "pages": found.pages, "items": listed, "skipped": found.skipped}


def source_stac_file(
    config_path: Path, policy_path: Path, options: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: bbox, datetime, asset, quarantine, max_downloads, max_bytes, audit (and
    resolver, in tests)."""
    try:
        config, policy = _inputs(config_path, policy_path, options)
        extra: dict[str, Any] = {"resolver": options["resolver"]} if "resolver" in options else {}
        if options.get("audit"):
            extra["audit"] = AuditLog(Path(options["audit"]))
        quarantine = Path(options.get("quarantine") or ".")
        provider = StacProvider(config, policy, quarantine, **extra)
        budget = Budget(
            options.get("max_downloads") or 1, options.get("max_bytes") or policy.limits.max_bytes
        )
        gateway = SourceGateway(policy, [provider], quarantine, budget, **extra)
    except (OSError, ValueError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    try:
        found = provider.search(tuple(options["bbox"]), options["datetime"])
    except Refused as refused:
        return {"ok": False, "refused": refused.code, "problems": [str(refused)]}, REFUSED
    except ValueError as error:
        return {"ok": False, "problems": [f"resposta STAC inutilizável: {error}"]}, UNUSABLE
    if not options.get("asset"):
        return _listing(found, gateway), OK
    offer = next((i.offer for i in found.items if i.offer.asset_id == options["asset"]), None)
    if offer is None:
        return {"ok": False, "problems": [f"asset não encontrado: {options['asset']}"]}, UNUSABLE
    try:
        download = gateway.download(offer)
    except Refused as refused:
        report = {"ok": False, "refused": refused.code, "problems": [str(refused)]}
        return {**report, "audit": refused.audit}, REFUSED
    return {
        "ok": True,
        "asset_id": offer.asset_id,
        "sha256": download.sha256,
        "bytes": download.size,
        "path": str(download.path),
        "rights": download.rights,
        "audit": download.audit,
    }, OK
