"""The matcher registry (EPIC-050 Lote 1, ADR-017, ADR-051, ADR-052, REQ-AIE-006,
REQ-AI-013): which matchers this instance knows, which capability of the ProcessingPlan
each one is, and which ModelPacks each AI matcher may use.

Invariants:
- matcher ids and capabilities never repeat;
- there is always a classic matcher: the CPU classic baseline works with no model at all
  (REQ-AIE-006); a classic matcher has no runtime, no pack and is never opt-in;
- an AI matcher names its runtime and is opt-in (ADR-052): it runs only when someone asks
  for it with a pinned pack; with no pack pinned it is known but cannot run;
- a pack is pinned by id, version and digest; its status says its lifecycle: provisional
  (usable, not promoted yet), promoted, or disabled (kept for the record, never used)
  (REQ-AI-013); the same pack or digest is never pinned twice;
- only packs whose licence is in `allowed_licenses` may run.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .fields import (
    HEX64,
    IDENT,
    SEMVER,
    RecoveryError,
    choice,
    entries,
    exact,
    field,
    prose,
    text,
    unique,
)
from .modelpack import RUNTIMES, SPDX

REGISTRY_SCHEMA_VERSION = "1.0.0"
KINDS = ("classic", "ai")
STATUSES = ("provisional", "promoted", "disabled")
CAPABILITY_REF = re.compile(IDENT.pattern[:-1] + "@" + SEMVER.pattern[1:])
MATCHER_KEYS = (
    "matcher_id",
    "matcher_version",
    "kind",
    "capability",
    "summary",
    "runtime",
    "opt_in",
    "packs",
)


@dataclass(frozen=True)
class PackPin:
    pack_id: str
    pack_version: str
    sha256: str
    status: str
    note: str


@dataclass(frozen=True)
class Matcher:
    matcher_id: str
    matcher_version: str
    kind: str
    capability: str  # capability_id@version in the ProcessingPlan catalog
    summary: str
    runtime: str | None
    opt_in: bool
    packs: tuple[PackPin, ...]

    @property
    def capability_id(self) -> str:
        return self.capability.split("@")[0]

    def pin(self, pack_id: str, version: str) -> PackPin | None:
        found = [p for p in self.packs if (p.pack_id, p.pack_version) == (pack_id, version)]
        return found[0] if found else None


@dataclass(frozen=True)
class MatcherRegistry:
    registry_version: str
    allowed_licenses: tuple[str, ...]
    matchers: tuple[Matcher, ...]

    def matcher(self, matcher_id: str) -> Matcher | None:
        found = [m for m in self.matchers if m.matcher_id == matcher_id]
        return found[0] if found else None


def _pin(record: Any, where: str) -> PackPin:
    row = exact(record, ("pack_id", "pack_version", "sha256", "status", "note"), where)
    return PackPin(
        pack_id=text(row, "pack_id", where, IDENT),
        pack_version=text(row, "pack_version", where, SEMVER),
        sha256=text(row, "sha256", where, HEX64),
        status=choice(row, "status", where, STATUSES),
        note=prose(row, "note", where),
    )


def _rules(matcher: Matcher, where: str) -> None:
    if matcher.kind == "classic" and (matcher.runtime, matcher.opt_in, matcher.packs) != (
        None,
        False,
        (),
    ):
        raise RecoveryError(f"{where}: casador clássico não tem runtime, pack nem opt-in")
    if matcher.kind == "ai" and (matcher.runtime is None or not matcher.opt_in):
        raise RecoveryError(f"{where}: casador de IA declara o runtime e é opt-in (ADR-052)")


def _matcher(record: Any, where: str) -> Matcher:
    row = exact(record, MATCHER_KEYS, where)
    runtime = row["runtime"]
    if runtime is not None and runtime not in RUNTIMES:
        raise RecoveryError(f"{where}: runtime deve ser null ou {', '.join(RUNTIMES)}")
    pins = entries(row, "packs", where)
    matcher = Matcher(
        matcher_id=text(row, "matcher_id", where, IDENT),
        matcher_version=text(row, "matcher_version", where, SEMVER),
        kind=choice(row, "kind", where, KINDS),
        capability=text(row, "capability", where, CAPABILITY_REF),
        summary=prose(row, "summary", where),
        runtime=runtime,
        opt_in=field(row, "opt_in", bool, where),
        packs=tuple(_pin(p, f"{where}: packs[{i}]") for i, p in enumerate(pins)),
    )
    _rules(matcher, where)
    unique([f"{p.pack_id}@{p.pack_version}" for p in matcher.packs], "pack", where)
    return matcher


def _licenses(record: Mapping[str, Any], where: str) -> tuple[str, ...]:
    values = entries(record, "allowed_licenses", where)
    if not values or any(not isinstance(v, str) or not SPDX.match(v) for v in values):
        raise RecoveryError(f"{where}: allowed_licenses lista identificadores SPDX")
    unique(values, "licença", where)
    return tuple(values)


def parse_registry(document: Any) -> MatcherRegistry:
    where = "registro de casadores"
    record = exact(
        document, ("schema_version", "registry_version", "allowed_licenses", "matchers"), where
    )
    if record["schema_version"] != REGISTRY_SCHEMA_VERSION:
        raise RecoveryError(f"{where}: schema_version deve ser {REGISTRY_SCHEMA_VERSION}")
    rows = entries(record, "matchers", where)
    matchers = tuple(_matcher(row, f"{where}: matchers[{i}]") for i, row in enumerate(rows))
    unique([m.matcher_id for m in matchers], "casador", where)
    unique([m.capability_id for m in matchers], "capability", where)
    unique([p.sha256 for m in matchers for p in m.packs], "digest de pack", where)
    if not any(m.kind == "classic" for m in matchers):
        raise RecoveryError(f"{where}: precisa de um casador clássico (REQ-AIE-006)")
    return MatcherRegistry(
        registry_version=text(record, "registry_version", where, SEMVER),
        allowed_licenses=_licenses(record, where),
        matchers=matchers,
    )
