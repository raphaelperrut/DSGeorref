"""May this ModelPack run here? (EPIC-050 Lote 1, ADR-052, REQ-AI-001, REQ-AIE-008)

The decision is pure: it takes the parsed manifest, the registry and what was found for
each file (SHA-256 and size, or nothing). Every check is reported, passed or not, so a
refusal always says why. The pack is usable only when every check passes:

1. `matcher`: the registry knows the manifest's matcher, and it is an AI matcher;
2. `runtime`: the pack is for the runtime that matcher runs on;
3. `capability`: the pack declares the matcher's capability;
4. `license`: the pack's licence is in the registry's allowed list;
5. `pin`: the registry pins this pack id and version with this very digest;
6. `status`: the pin is not disabled;
7. `files`: every file of the manifest is there, with its SHA-256 and size.

Nothing here downloads, imports a runtime or opens a model.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .modelpack import ModelPack
from .registry import MatcherRegistry, PackPin

VERIFICATION_SCHEMA_VERSION = "1.0.0"
SIGNATURE_NOTE = "pendente (EPIC-080): integridade garantida só pelo hash pinado no registro"


@dataclass(frozen=True)
class Found:
    sha256: str
    bytes: int


@dataclass(frozen=True)
class Check:
    check: str
    ok: bool
    detail: str


def _matcher_checks(registry: MatcherRegistry, pack: ModelPack) -> list[Check]:
    matcher = registry.matcher(pack.matcher_id)
    if matcher is None or matcher.kind != "ai":
        what = "desconhecido" if matcher is None else "não é de IA"
        return [Check("matcher", False, f"casador {pack.matcher_id} {what} no registro")]
    runtime_ok = matcher.runtime == pack.runtime
    capability_ok = matcher.capability_id in pack.capabilities
    return [
        Check("matcher", True, f"{matcher.matcher_id}@{matcher.matcher_version}"),
        Check("runtime", runtime_ok, f"pack: {pack.runtime}; casador: {matcher.runtime}"),
        Check("capability", capability_ok, f"o casador é a capability {matcher.capability}"),
    ]


def _pin_checks(registry: MatcherRegistry, pack: ModelPack) -> tuple[list[Check], PackPin | None]:
    matcher = registry.matcher(pack.matcher_id)
    pin = None if matcher is None else matcher.pin(pack.pack_id, pack.version)
    if pin is None:
        missing = f"{pack.pack_id}@{pack.version} não está pinado no registro"
        return [Check("pin", False, missing)], None
    same = pin.sha256 == pack.sha256
    detail = "digest pinado confere" if same else "digest diferente do pinado no registro"
    status = Check("status", pin.status != "disabled", f"{pin.status}: {pin.note}")
    return [Check("pin", same, detail), status], pin


def _file_rows(pack: ModelPack, found: Mapping[str, Found | None]) -> list[dict[str, Any]]:
    rows = []
    for item in pack.files:
        seen = found.get(item.name)
        rows.append(
            {
                "name": item.name,
                "expected_sha256": item.sha256,
                "found_sha256": None if seen is None else seen.sha256,
                "expected_bytes": item.bytes,
                "found_bytes": None if seen is None else seen.bytes,
                "ok": seen == Found(item.sha256, item.bytes),
            }
        )
    return rows


def verify_pack(
    registry: MatcherRegistry,
    pack: ModelPack,
    found: Mapping[str, Found | None],
) -> tuple[list[Check], list[dict[str, Any]], PackPin | None]:
    """All the checks, the row of each file and the pin (None when not pinned)."""
    checks = _matcher_checks(registry, pack)
    allowed = pack.license_spdx in registry.allowed_licenses
    checks.append(Check("license", allowed, f"{pack.license_spdx} ({pack.license_source})"))
    pinned, pin = _pin_checks(registry, pack)
    checks += pinned
    rows = _file_rows(pack, found)
    bad = [row["name"] for row in rows if not row["ok"]]
    detail = "todos conferem" if not bad else "ausentes ou diferentes: " + ", ".join(bad)
    checks.append(Check("files", not bad, detail))
    return checks, rows, pin


def verification_document(
    registry: MatcherRegistry,
    registry_sha256: str,
    pack: ModelPack,
    manifest_sha256: str,
    found: Mapping[str, Found | None],
) -> dict[str, Any]:
    """The modelpack-verification 1.0.0 report."""
    checks, rows, pin = verify_pack(registry, pack, found)
    usable = all(c.ok for c in checks)
    matcher = registry.matcher(pack.matcher_id)
    return {
        "schema_version": VERIFICATION_SCHEMA_VERSION,
        "ok": usable,
        "verdict": "usable" if usable else "refused",
        "pack": {
            "id": pack.pack_id,
            "version": pack.version,
            "sha256": pack.sha256,
            "manifest_sha256": manifest_sha256,
        },
        "matcher": None
        if matcher is None
        else {"matcher_id": matcher.matcher_id, "capability": matcher.capability},
        "registry": {"registry_version": registry.registry_version, "sha256": registry_sha256},
        "status": None if pin is None else pin.status,
        "checks": [{"check": c.check, "ok": c.ok, "detail": c.detail} for c in checks],
        "files": rows,
        "signature": SIGNATURE_NOTE,
    }
