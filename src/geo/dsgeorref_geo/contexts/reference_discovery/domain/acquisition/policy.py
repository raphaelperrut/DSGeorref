"""The acquisition policy (EPIC-060 Lote 1, ADR-069 D1, REQ-SRC-005).

`acquisition-policy` 1.0.0 is an Application Profile: how a lot may acquire reference scenes.
- `mode`: `none` (nothing is downloaded; the preview is still made), `preview_consent` (the
  preview, and a download only with a consent bound to it; the default) or `automatic` (no
  question when every scene is free, authorised and within the limits, D4);
- `sources`: the sources the lot may acquire from (any other is blocked);
- `limits`: `max_scenes` and `max_bytes` of one preview for `automatic` (null: no limit).
Nothing here can buy: a paid or ambiguous scene is blocked whatever the mode (D5).
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import AcquisitionError

POLICY_VERSION = "1.0.0"
MODES = ("none", "preview_consent", "automatic")
KEYS = {"schema_version", "policy_id", "provisional", "mode", "sources", "limits"}
SOURCE = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
POLICY_ID = re.compile(r"^[a-z0-9][a-z0-9.-]{1,79}$")


@dataclass(frozen=True)
class AcquisitionPolicy:
    policy_id: str
    provisional: bool
    mode: str
    sources: tuple[str, ...]
    max_scenes: int | None
    max_bytes: int | None


def _limit(limits: Mapping[str, Any], key: str) -> int | None:
    value = limits.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise AcquisitionError(f"política de aquisição: limits.{key} deve ser inteiro >= 1 ou nulo")
    return value


def _sources(sources: Any, w: str) -> tuple[str, ...]:
    if not isinstance(sources, list) or not sources or len(set(map(str, sources))) != len(sources):
        raise AcquisitionError(f"{w}: sources deve ser uma lista não vazia de fontes distintas")
    if not all(isinstance(s, str) and SOURCE.match(s) for s in sources):
        raise AcquisitionError(f"{w}: sources com id de fonte inválido")
    return tuple(sources)


def parse_acquisition_policy(document: Any) -> AcquisitionPolicy:
    w = "política de aquisição"
    if not isinstance(document, Mapping) or set(document) != KEYS:
        raise AcquisitionError(f"{w}: chaves devem ser exatamente {', '.join(sorted(KEYS))}")
    if document["schema_version"] != POLICY_VERSION:
        raise AcquisitionError(f"{w}: schema_version deve ser {POLICY_VERSION}")
    if not isinstance(document["policy_id"], str) or not POLICY_ID.match(document["policy_id"]):
        raise AcquisitionError(f"{w}: policy_id inválido")
    if not isinstance(document["provisional"], bool) or document["mode"] not in MODES:
        raise AcquisitionError(f"{w}: provisional booleano e mode um de {', '.join(MODES)}")
    sources = _sources(document["sources"], w)
    limits = document["limits"]
    if not isinstance(limits, Mapping) or set(limits) != {"max_scenes", "max_bytes"}:
        raise AcquisitionError(f"{w}: limits deve ter max_scenes e max_bytes")
    return AcquisitionPolicy(
        document["policy_id"], document["provisional"], document["mode"],
        sources, _limit(limits, "max_scenes"), _limit(limits, "max_bytes"),
    )  # fmt: skip
