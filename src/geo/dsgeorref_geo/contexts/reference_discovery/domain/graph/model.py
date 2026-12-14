"""The verified reference graph (EPIC-053, ADR-063, REQ-REF-001): what a node, an edge and
the graph's profile are.

Nodes are the photos of a run. A `seed` edge goes from a photo to the external reference
(the SGV accepted it, or a person approved a reviewable one: `owner_approved`); an `intra`
edge goes from a dependent photo to a seed photo, with direct evidence: the dependent's own
candidate, matched against the seed's rendering, and its own SGV verdict. Only `verified`
edges connect; `refused` keeps an attempt that failed, `invalidated` one whose inputs
changed since the graph was made.
"""

from dataclasses import dataclass

from .errors import GraphError

KINDS = ("seed", "intra")
STATES = ("verified", "refused", "invalidated")
SEED_ORIGINS = ("sgv_accepted", "owner_approved")
VERDICTS = ("accepted", "reviewable", "rejected")
CHOICES = ("transfer_error_then_coverage",)
EXTERNAL = "external:"  # an edge's `to` naming the external reference asset


@dataclass(frozen=True)
class Approval:
    """A person's approval of a reviewable photo as a reference (ADR-048): the verdict
    stays as it was; this record sits beside it."""

    by: str
    reason: str
    at: str
    verdict_sha256: str


@dataclass(frozen=True)
class Node:
    node_id: str  # the pair id of the run
    target_asset_id: str
    candidate_sha256: str | None
    verdict_sha256: str | None
    verdict: str | None
    approval: Approval | None = None

    def may_seed(self) -> bool:
        """Accepted, or reviewable with a person's approval of this very verdict."""
        if self.verdict == "accepted":
            return True
        return (
            self.verdict == "reviewable"
            and self.approval is not None
            and self.approval.verdict_sha256 == self.verdict_sha256
        )


@dataclass(frozen=True)
class Evidence:
    """What an intra edge rests on: the dependent's own candidate and SGV verdict, with the
    SGV's measurements of the dependent's result (on its matches with the seed's
    rendering), by which attempts through different neighbours are compared."""

    candidate_sha256: str
    verdict_sha256: str
    verdict: str
    transfer_error_p50_m: float | None
    coverage_cells: float | None
    inlier_ratio: float | None


@dataclass(frozen=True)
class Edge:
    edge_id: str
    kind: str
    source: str  # the photo that depends on the edge
    target: str  # external:<asset> for a seed, a node id for an intra edge
    state: str
    reason: str
    origin: str | None = None  # seed: sgv_accepted | owner_approved
    evidence: Evidence | None = None  # intra
    chosen: bool = False  # intra: the one the dependent keeps

    @property
    def verified(self) -> bool:
        return self.state == "verified"


@dataclass(frozen=True)
class GraphProfile:
    max_depth: int = 1
    choice: str = "transfer_error_then_coverage"

    def __post_init__(self) -> None:
        if self.max_depth != 1:
            raise GraphError("perfil do grafo: max_depth 1 é o único aceito (ADR-063)")
        if self.choice not in CHOICES:
            raise GraphError(f"perfil do grafo: escolha desconhecida {self.choice!r}")
