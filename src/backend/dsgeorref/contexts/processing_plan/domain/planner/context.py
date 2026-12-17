"""What the planner knows before anything runs (EPIC-029 Lote 2, REQ-AI-014).

A planning context names the stages the plan wants, the evidence already available
(from outside the stages, or produced by an earlier run), the profiles pinned by SHA-256
for each kind a capability may need, and the budget of the plan: work units per image and
whether the network may be used. It parses fail-closed and has a canonical digest (the
order evidence and profiles are written in does not change it), so the same context always
yields the same eligibility.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..catalog import EVIDENCE, PlanError, StageCatalog, digest
from ..catalog.capabilities import PROFILE_KINDS
from ..catalog.fields import keys, names, version

CONTEXT_SCHEMA_VERSION = "1.2.0"  # 1.2.0: the scene search's pins (EPIC-059)
HEX64 = re.compile(r"^[a-f0-9]{64}$")


@dataclass(frozen=True)
class PlanningContext:
    stages: tuple[str, ...]
    evidence: frozenset[str]
    profiles: Mapping[str, str]  # profile kind -> SHA-256 of the pinned profile
    work_units_per_item: int
    network: bool
    digest: str


def _profiles(record: Any, where: str) -> dict[str, str]:
    if not isinstance(record, Mapping) or any(k not in PROFILE_KINDS for k in record):
        raise PlanError(f"{where}: profiles usa só {', '.join(PROFILE_KINDS)}")
    if any(not isinstance(v, str) or not HEX64.match(v) for v in record.values()):
        raise PlanError(f"{where}: cada perfil é fixado pelo SHA-256")
    return dict(sorted(record.items()))


def parse_context(document: Any, stages: StageCatalog) -> PlanningContext:
    where = "contexto de planejamento"
    record = keys(document, ("schema_version", "stages", "evidence", "profiles", "budget"), where)
    version(record, CONTEXT_SCHEMA_VERSION, where)
    known = tuple(s.stage_id for s in stages.stages)
    wanted = names(record, "stages", where, known)
    if not wanted:
        raise PlanError(f"{where}: ao menos uma etapa")
    if list(wanted) != [s for s in known if s in wanted]:
        raise PlanError(f"{where}: as etapas seguem a ordem do catálogo")
    budget = keys(record["budget"], ("work_units_per_item", "network"), f"{where}: budget")
    units, network = budget["work_units_per_item"], budget["network"]
    if isinstance(units, bool) or not isinstance(units, int) or units < 1:
        raise PlanError(f"{where}: budget.work_units_per_item deve ser inteiro >= 1")
    if not isinstance(network, bool):
        raise PlanError(f"{where}: budget.network deve ser booleano")
    evidence = names(record, "evidence", where, EVIDENCE)
    profiles = _profiles(record["profiles"], where)
    canonical = {  # the digest ignores the order evidence and profiles were written in
        "schema_version": CONTEXT_SCHEMA_VERSION,
        "stages": list(wanted),
        "evidence": sorted(evidence),
        "profiles": profiles,
        "budget": {"work_units_per_item": units, "network": network},
    }
    return PlanningContext(
        stages=wanted,
        evidence=frozenset(evidence),
        profiles=profiles,
        work_units_per_item=units,
        network=network,
        digest=digest(canonical),
    )
