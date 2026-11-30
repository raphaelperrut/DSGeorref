"""EPIC-069: the scheduler's own signals, read from PostgreSQL (REQ-SMO-001, ADR-040).

Metrics carry only labels from closed sets (Owner decision 2 of #233): a kind the resource
profile does not declare counts as `other`, so a plan with new kinds never adds series.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .model import JobError

MIN_WINDOW, MAX_WINDOW = 60, 86400


@dataclass(frozen=True)
class ObservabilityProfile:
    window_seconds: int
    other_kind: str

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "ObservabilityProfile":
        try:
            metrics = document["metrics"]
            window, other = metrics["window_seconds"], metrics["other_kind"]
        except (KeyError, TypeError) as error:
            raise JobError("invalid_input") from error
        if type(window) is not int or not MIN_WINDOW <= window <= MAX_WINDOW:
            raise JobError("invalid_input")
        if other != "other":
            raise JobError("invalid_input")
        return cls(window, other)
