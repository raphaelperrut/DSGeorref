"""EPIC-018 batch rules: the admission window and the state of an item from its stages.

Pure domain: no I/O. PostgreSQL stays the authority; reconcile checks the same rules.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

from dsgeorref.contexts.job_orchestration.domain.jobs.model import UNIT_OPEN, JobError


@dataclass(frozen=True)
class BatchProfile:
    """EPIC-018 admission window: how many items of one batch may be open at once.

    The window bounds the fan-out of a batch (REQ-BEX-002/008, ADR-039); limits of the
    whole machine (RAM, CPU, GPU, disk) belong to the Resource Governor (EPIC-019).
    """

    items_in_flight: int = 8
    MAX: ClassVar[int] = 256

    def __post_init__(self) -> None:
        value = self.items_in_flight
        if type(value) is not int or not 1 <= value <= self.MAX:
            raise JobError("invalid_input")

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "BatchProfile":
        try:
            return cls(document["window"]["items_in_flight"])
        except (KeyError, TypeError) as error:
            raise JobError("invalid_input") from error


def item_state(units: Iterable[Mapping[str, Any]], admitted: bool = True) -> str:
    """State of an item from its stages (each a mapping with `state` and `attempts`).

    An item not yet admitted to the batch window waits pending (cancelled if its
    stages were cancelled before it got in). An admitted item is open while a stage
    can still run; then succeeded when every stage did, failed when one failed or was
    quarantined (later stages stay blocked), else cancelled.
    """
    rows = list(units)
    states = [row["state"] for row in rows]
    if not states:
        raise JobError("invalid_input")
    if not admitted:
        return "cancelled" if "cancelled" in states else "pending"
    if all(state == "succeeded" for state in states):
        return "succeeded"
    if any(state in UNIT_OPEN for state in states):
        return _open_state(rows)
    if any(state in {"failed", "quarantined"} for state in states):
        return "failed"
    return "cancelled"


def _open_state(rows: list[Mapping[str, Any]]) -> str:
    """An open item runs once any of its stages was attempted or succeeded."""
    started = any(row["attempts"] > 0 or row["state"] == "succeeded" for row in rows)
    return "running" if started else "pending"
