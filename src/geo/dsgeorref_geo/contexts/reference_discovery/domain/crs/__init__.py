"""The CRS of a reference: use it, reproject it or refuse it (EPIC-058 Lote 1, D6,
REQ-CRS-005, ADR-041).

The system reprojects on its own whenever the CRS of a reference is known: a FathomDEM
tile in EPSG:4326 read under a photo in EPSG:32723, a reference in a neighbouring UTM
zone or in SIRGAS 2000. It refuses only when reprojecting would silently produce a wrong
answer, each case with its own problem code:

| Problem | When |
|---|---|
| `missing` | the file has no CRS |
| `ambiguous` | the CRS cannot be named by a single EPSG code |
| `mismatch` | the provider declared one EPSG code and the file carries another |
| `implausible` | the footprint falls outside where that CRS is valid (with a margin), or
| | cannot be converted at all (UTM metres read as degrees, for instance) |
| `roundtrip` | going to the target CRS and back moves a corner more than the tolerance |

The answer is `same` (nothing to do), `reproject` (with the operation that will be used
and the round-trip error, recorded for the lineage) or `crs_blocked` (with the problem).
The reference is then left out with that reason, and the batch goes on.
"""

import re
from dataclasses import dataclass

STATES = ("same", "reproject", "crs_blocked")
PROBLEMS = ("missing", "ambiguous", "mismatch", "implausible", "roundtrip")
EPSG = re.compile(r"^EPSG:[0-9]{4,6}$")


@dataclass(frozen=True)
class CrsAssessment:
    state: str
    reason: str
    source: str | None  # EPSG code of the reference, when it could be named
    target: str
    problem: str | None = None
    operation: str | None = None  # the coordinate operation, for `reproject`
    roundtrip_m: float | None = None

    @property
    def usable(self) -> bool:
        return self.state != "crs_blocked"

    def document(self) -> dict[str, object]:
        return {
            "state": self.state,
            "reason": self.reason,
            "source": self.source,
            "target": self.target,
            "problem": self.problem,
            "operation": self.operation,
            "roundtrip_m": self.roundtrip_m,
        }


def blocked(problem: str, reason: str, target: str, source: str | None = None) -> CrsAssessment:
    if problem not in PROBLEMS:
        raise ValueError(f"problema de CRS desconhecido: {problem}")
    return CrsAssessment("crs_blocked", reason, source, target, problem)


def accepted(
    source: str, target: str, operation: str | None, roundtrip_m: float, tolerance_m: float
) -> CrsAssessment:
    """`same` or `reproject`, unless the round trip moved a point beyond the tolerance."""
    if source == target:
        return CrsAssessment("same", "o CRS da referência já é o de trabalho", source, target)
    if not roundtrip_m <= tolerance_m:  # also refuses NaN
        return blocked(
            "roundtrip",
            f"ida e volta {source} → {target} erra {roundtrip_m:.3g} m (limite {tolerance_m} m)",
            target,
            source,
        )
    return CrsAssessment(
        "reproject",
        f"reprojetar de {source} para {target}",
        source,
        target,
        None,
        operation,
        roundtrip_m,
    )
