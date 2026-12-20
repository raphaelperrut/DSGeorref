"""What may be acquired, scene by scene (EPIC-060 Lote 1, ADR-069 D4, D5, D7).

`decide(items, policy)` answers, for each scene of a preview, one action and its reason:
- `have`: already in the operator's folder or downloaded before (D7: not an acquisition);
- `blocked`: the gateway did not find it `available` nor behind an account (paid, unknown
  cost, unclassified, no rights record, licence expired, host or type refused...), or its
  source is not in the policy; no consent ever unlocks it (D5);
- `operator`: behind an account at the provider: the operator downloads it (D5, D18);
- `not_acquired`: the policy's mode is `none`;
- `automatic`: mode `automatic`, and every scene to download is available, has a known size
  and fits the limits (D4);
- `needs_consent`: everything else that is available: downloaded only with a consent bound
  to this very preview (D3).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from .policy import AcquisitionPolicy

ACTIONS = ("have", "blocked", "operator", "not_acquired", "automatic", "needs_consent")
ORIGINS = ("catalogue", "operator_folder", "downloaded_before")


@dataclass(frozen=True)
class Item:
    """One scene of a preview: the gateway's availability state for it, its size, origin."""

    scene_id: str
    source_id: str
    availability: str
    size_bytes: int | None
    origin: str = "catalogue"


@dataclass(frozen=True)
class Outcome:
    scene_id: str
    source_id: str
    action: str
    reason: str


def _fixed(item: Item, policy: AcquisitionPolicy) -> Outcome | None:
    """The answer that does not depend on the other scenes, if any."""
    if item.origin != "catalogue":
        return Outcome(item.scene_id, item.source_id, "have", f"origem: {item.origin}")
    if item.source_id not in policy.sources:
        return Outcome(item.scene_id, item.source_id, "blocked", "fonte fora da política")
    if item.availability == "requires_authorization":
        return Outcome(item.scene_id, item.source_id, "operator", "exige conta no provedor")
    if item.availability != "available":
        return Outcome(item.scene_id, item.source_id, "blocked", item.availability)
    if policy.mode == "none":
        return Outcome(item.scene_id, item.source_id, "not_acquired", "política sem aquisição")
    return None


def _automatic(items: Sequence[Item], policy: AcquisitionPolicy) -> tuple[bool, str]:
    sizes = [i.size_bytes for i in items]
    if policy.mode != "automatic":
        return False, "a política pede consentimento sobre a prévia"
    if any(s is None for s in sizes):
        return False, "tamanho desconhecido: automático não vale"
    if policy.max_scenes is not None and len(items) > policy.max_scenes:
        return False, f"{len(items)} cenas acima do limite de {policy.max_scenes}"
    total = sum(s for s in sizes if s is not None)
    if policy.max_bytes is not None and total > policy.max_bytes:
        return False, f"{total} bytes acima do limite de {policy.max_bytes}"
    return True, "gratuita, autorizada e dentro dos limites"


def decide(items: Sequence[Item], policy: AcquisitionPolicy) -> list[Outcome]:
    found: dict[str, Outcome] = {}
    open_ = []
    for item in items:
        fixed = _fixed(item, policy)
        if fixed is None:
            open_.append(item)
        else:
            found[item.scene_id] = fixed
    auto, why = _automatic(open_, policy)
    for item in open_:
        action = "automatic" if auto else "needs_consent"
        found[item.scene_id] = Outcome(item.scene_id, item.source_id, action, why)
    return [found[i.scene_id] for i in items]
