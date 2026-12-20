"""The states of a reference scene, kept apart (EPIC-060 Lote 1, ADR-069 D2, REQ-SRC-005).

`acquisition-ledger` 1.0.0 is append-only: one entry per step a scene takes, in order.

| State | Comes from | Evidence |
|---|---|---|
| `searched` | (first) | `search_sha256` |
| `selected` | `searched` | `search_sha256` |
| `previewed` | `selected` | `preview_sha256` |
| `consented` | `previewed` | `consent_sha256` |
| `downloaded` | `consented`, or `previewed` with `automatic: true` | `sha256`, `availability` |
| `provided` | `previewed`, `selected` (the operator's folder, D7) | `sha256` |
| `used` | `downloaded`, `provided` | `sha256` (the same file), `reference_sha256` |
| `blocked` | `searched`, `selected`, `previewed` | `reason` (terminal) |
| `not_acquired` | `previewed` | `reason` (terminal) |

A download is only of a scene the gateway found `available` (fail-closed, D5), and is never a
step away from its search: searching, selecting, downloading and using are distinct states.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from .errors import AcquisitionError

LEDGER_VERSION = "1.0.0"
HEX64 = re.compile(r"^[a-f0-9]{64}$")
FROM: dict[str, tuple[str | None, ...]] = {
    "searched": (None,),
    "selected": ("searched",),
    "previewed": ("selected",),
    "consented": ("previewed",),
    "downloaded": ("consented", "previewed"),
    "provided": ("previewed", "selected"),
    "used": ("downloaded", "provided"),
    "blocked": ("searched", "selected", "previewed"),
    "not_acquired": ("previewed",),
}
EVIDENCE = {
    "searched": ("search_sha256",), "selected": ("search_sha256",),
    "previewed": ("preview_sha256",), "consented": ("consent_sha256",),
    "downloaded": ("sha256", "availability"), "provided": ("sha256",),
    "used": ("sha256", "reference_sha256"), "blocked": ("reason",),
    "not_acquired": ("reason",),
}  # fmt: skip
ENTRY = {"seq", "scene_id", "source_id", "state", "at", "evidence"}


def _evidence(state: str, evidence: Any, where: str) -> Mapping[str, Any]:
    if not isinstance(evidence, Mapping):
        raise AcquisitionError(f"{where}: evidence ausente")
    for key in EVIDENCE[state]:
        value = evidence.get(key)
        hashed = key.endswith("sha256")
        if not isinstance(value, str) or (hashed and not HEX64.match(value)) or not value:
            raise AcquisitionError(f"{where}: {state} exige {key}")
    return evidence


def _step(previous: Mapping[str, Any] | None, entry: Mapping[str, Any], where: str) -> None:
    state = entry["state"]
    before = None if previous is None else previous["state"]
    if before not in FROM[state]:
        raise AcquisitionError(f"{where}: {before or 'início'} -> {state} não é permitido")
    evidence = _evidence(state, entry["evidence"], where)
    if state == "downloaded":
        if evidence["availability"] != "available":
            raise AcquisitionError(f"{where}: download de cena {evidence['availability']}")
        if before == "previewed" and evidence.get("automatic") is not True:
            raise AcquisitionError(f"{where}: download sem consentimento nem política automática")
    if state == "used" and evidence["sha256"] != previous["evidence"]["sha256"]:  # type: ignore[index]
        raise AcquisitionError(f"{where}: usado um arquivo diferente do adquirido")


def check_ledger(document: Any) -> dict[str, str]:
    """The last state of each scene; refuses a ledger whose steps do not follow (fail-closed)."""
    w = "registro de aquisição"
    keys = {"schema_version", "lot_id", "policy_sha256", "entries"}
    if not isinstance(document, Mapping) or set(document) != keys:
        raise AcquisitionError(f"{w}: chaves devem ser exatamente {', '.join(sorted(keys))}")
    if document["schema_version"] != LEDGER_VERSION or not HEX64.match(
        str(document["policy_sha256"])
    ):
        raise AcquisitionError(f"{w}: versão {LEDGER_VERSION} e policy_sha256 esperados")
    entries: Sequence[Any] = document["entries"]
    last: dict[str, Mapping[str, Any]] = {}
    for index, entry in enumerate(entries, start=1):
        where = f"{w}: entrada {index}"
        if not isinstance(entry, Mapping) or set(entry) != ENTRY or entry["seq"] != index:
            raise AcquisitionError(f"{where}: campos ou seq inválidos")
        if entry["state"] not in FROM:
            raise AcquisitionError(f"{where}: estado desconhecido {entry['state']}")
        _step(last.get(entry["scene_id"]), entry, where)
        last[entry["scene_id"]] = entry
    return {scene: entry["state"] for scene, entry in last.items()}
