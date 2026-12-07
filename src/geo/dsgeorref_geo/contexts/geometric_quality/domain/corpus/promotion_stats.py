"""The statistics of the promotion gate 2.0 (EPIC-028 Lote 3, REQ-SRG-003, ADR-053).

Accept rates are counted per group: the total and every stratum value present among the
positives. A small group never passes on luck: the gate compares the floor with the
Wilson score lower bound of the rate, at the profile's confidence, so two accepts out of
two weigh far less than two hundred out of two hundred. The baseline's rates are counted
from its layer the same way: accepted within the tolerance over positives.
"""

import math
from collections.abc import Mapping
from typing import Any

from .records import CorpusError, Pair


def wilson_lower(successes: int, total: int, z: float) -> float:
    """Lower bound of the Wilson score interval; 0 for an empty group."""
    if total == 0:
        return 0.0
    rate = successes / total
    spread = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
    return (rate + z * z / (2 * total) - spread) / (1 + z * z / total)


def groups(positives: list[Pair]) -> dict[str, list[Pair]]:
    found: dict[str, list[Pair]] = {"total": list(positives)}
    for pair in positives:
        for key, value in pair.strata.items():
            found.setdefault(f"{key}={value}", []).append(pair)
    return dict(sorted(found.items()))


def baseline_rates(layer: Mapping[str, Any], tolerance_m: float) -> dict[str, float]:
    """Rate within tolerance of every group of a baseline layer that has positives."""
    try:
        return {
            name: sum(r <= tolerance_m for r in bucket["accepted_rmse_m"]) / bucket["positives"]
            for name, bucket in layer["strata"].items()
            if bucket["positives"] > 0
        }
    except (KeyError, TypeError, ZeroDivisionError) as error:
        raise CorpusError(f"baseline malformado: {error}") from error
