"""EPIC-019 Lote 2 rules: fair admission on one machine (REQ-SCH-001, REQ-SCH-003, REQ-SCH-004).

Pure domain: the application gathers a Contention view under the governor lock and
`arbitrate` decides. Order: circuit breaker of the kind, the project's quota of concurrent
stages, shares of project and job, fit against the budget (minus the interactive reserve),
aging of the oldest waiting stage. Shares and aging are work-conserving: they only hold a
stage back while another stage actually waits for resources. The quota of concurrent
stages (EPIC-068) is containment, set by an administrator: it holds whether anyone waits
or not. Interactive stages are exempt from quota, shares and aging.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from .governor import DIMENSIONS, Capacity, Demand, Fairness, ResourceProfile, decide

# Waiting for one of these means wanting capacity now: it is contention.
CONTENDING = frozenset({"memory", "cpu", "temp_disk", "vram", "interactive_reserve", "aging"})
# Every reason a stage may wait for, as the database stores it (jobs_v12) and the API shows
# it. The API list is extensible (EPIC-069): clients accept a reason they do not know.
WAIT_REASONS = (
    "capacity_unknown",
    "capacity_stale",
    "circuit_open",
    "project_quota",
    "project_share",
    "job_share",
    "memory",
    "cpu",
    "temp_disk",
    "vram",
    "interactive_reserve",
    "aging",
)


@dataclass(frozen=True)
class Waiting:
    """A pending stage the governor turned away, still asking."""

    unit_id: Any
    job_id: Any
    project_id: Any
    resource_class: str
    demand: Demand
    since: datetime | None
    reason: str
    priority: str = "normal"


@dataclass(frozen=True)
class Circuit:
    """Leases of the kind that expired inside the window, the last one, and live probes."""

    failures: int = 0
    last_failure: datetime | None = None
    running: int = 0


@dataclass(frozen=True)
class Quota:
    """An administrator's limits on a project (EPIC-068); None is the global policy."""

    share: float | None = None
    max_stages: int | None = None


@dataclass(frozen=True)
class Contention:
    total: Demand
    project: Demand
    job: Demand
    waiting: Sequence[Waiting] = ()
    circuit: Circuit = Circuit()
    quota: Quota = Quota()
    project_stages: int = 0  # the project's running non-interactive stages


@dataclass(frozen=True)
class Candidate:
    unit_id: Any
    job_id: Any
    project_id: Any
    resource_class: str
    since: datetime | None
    priority: str = "normal"


def scale(budget: Demand, ratio: float) -> Demand:
    return Demand(*(int(getattr(budget, name) * ratio) for name in DIMENSIONS))


def exceeds(total: Demand, limit: Demand, need: Demand) -> str | None:
    """The first dimension the stage needs where total passes limit."""
    for name in DIMENSIONS:
        if getattr(need, name) and getattr(total, name) > getattr(limit, name):
            return "cpu" if name == "cpu_millicores" else name.rsplit("_", 1)[0]
    return None


def circuit_open(fairness: Fairness, circuit: Circuit, now: datetime) -> bool:
    """Open while the kind keeps losing leases; after the cooldown one probe at a time."""
    if circuit.failures < fairness.circuit_failures or circuit.last_failure is None:
        return False
    if (now - circuit.last_failure).total_seconds() < fairness.circuit_cooldown_seconds:
        return True
    return circuit.running > 0


def share(
    fairness: Fairness, budget: Demand, view: Contention, need: Demand, who: Candidate
) -> str | None:
    """Quotas: a project (then a job of the project) past its share yields to the others.

    Only while a rival waits for capacity, and only once it already holds something:
    a project or job with nothing running may always start one stage, however large."""
    rivals = [w for w in view.waiting if w.reason in CONTENDING and w.unit_id != who.unit_id]
    project_share = project_share_of(fairness, view.quota)
    project_limit = scale(budget, project_share)
    others = any(w.project_id != who.project_id for w in rivals)
    if others and view.project != Demand() and exceeds(view.project + need, project_limit, need):
        return "project_share"
    siblings = any(w.project_id == who.project_id and w.job_id != who.job_id for w in rivals)
    job_limit = scale(budget, project_share * fairness.job_share)
    if siblings and view.job != Demand() and exceeds(view.job + need, job_limit, need):
        return "job_share"
    return None


def project_share_of(fairness: Fairness, quota: Quota) -> float:
    """A quota only narrows the global share: it never grants more."""
    return (
        fairness.project_share if quota.share is None else min(quota.share, fairness.project_share)
    )


def contained(view: Contention) -> bool:
    """The project already runs as many stages as its quota allows."""
    return view.quota.max_stages is not None and view.project_stages >= view.quota.max_stages


def budget_for(profile: ResourceProfile, budget: Demand, resource_class: str) -> Demand:
    """The interactive reserve is kept out of reach of every other class.

    Interactive stages use no VRAM, so VRAM is never held back for them."""
    if resource_class == "interactive":
        return budget
    kept = scale(budget, 1 - profile.fairness.interactive_reserve_ratio)
    return replace(kept, vram_bytes=budget.vram_bytes)


def protected(
    profile: ResourceProfile, budget: Demand, view: Contention, who: Candidate, now: datetime
) -> Waiting | None:
    """The aged stage that newer stages must leave room for, if any (starvation guard)."""
    fairness = profile.fairness
    mine = fairness.age(who.resource_class, who.since, now, who.priority)
    best: Waiting | None = None
    for stage in view.waiting:
        if stage.unit_id == who.unit_id or stage.reason not in CONTENDING:
            continue
        aged = fairness.age(stage.resource_class, stage.since, now, stage.priority)
        if aged < fairness.aging_seconds or aged <= mine:
            continue
        if exceeds(stage.demand, budget_for(profile, budget, stage.resource_class), stage.demand):
            continue  # never fits alone: guarding it would stop the machine
        if best is None or aged > fairness.age(best.resource_class, best.since, now, best.priority):
            best = stage
    return best


def arbitrate(
    profile: ResourceProfile,
    capacity: Capacity | None,
    view: Contention,
    need: Demand,
    who: Candidate,
    now: datetime,
) -> str | None:
    """None admits the stage; otherwise why it waits. Interactive skips shares and aging."""
    reason = decide(profile, capacity, view.total, need, now)
    if reason in ("capacity_unknown", "capacity_stale") or capacity is None:
        return reason
    if circuit_open(profile.fairness, view.circuit, now):
        return "circuit_open"
    interactive = who.resource_class == "interactive"
    if not interactive and contained(view):
        return "project_quota"
    if not interactive and (reason := share(profile.fairness, capacity.budget, view, need, who)):
        return reason
    if dimension := exceeds(view.total + need, capacity.budget, need):
        return dimension
    if exceeds(view.total + need, budget_for(profile, capacity.budget, who.resource_class), need):
        return "interactive_reserve"
    old = None if interactive else protected(profile, capacity.budget, view, who, now)
    if old is not None and exceeds(
        view.total + need + old.demand,
        budget_for(profile, capacity.budget, old.resource_class),
        old.demand + need,
    ):
        return "aging"
    return None
