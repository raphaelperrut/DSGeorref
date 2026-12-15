"""The verified reference graph (EPIC-053, ADR-063, REQ-REF-001): what a node, an edge and
the graph's profile are.

Nodes are the photos of a run. A `seed` edge goes from a photo to the external reference
(the SGV accepted it, or a person approved a reviewable one: `owner_approved`); an `intra`
edge goes from a dependent photo to a seed photo (or, at hop 2, to a photo recovered at hop
1; ADR-065), with direct evidence: the dependent's own candidate, matched against the
rendering it leans on, and its own SGV verdict. Only `verified`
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
    pose_sha256: str | None = None  # its camera pose (with the project; EPIC-056, ADR-066)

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
    rendering), by which attempts through different neighbours are compared; from
    reference-graph 1.3.0 (EPIC-056, ADR-066), also the attempt's camera pose and the
    raster the dependent was matched against, so the lineage reaches every input."""

    candidate_sha256: str
    verdict_sha256: str
    verdict: str
    transfer_error_p50_m: float | None
    coverage_cells: float | None
    inlier_ratio: float | None
    pose_sha256: str | None = None  # the attempt's camera pose (EPIC-056, ADR-066)
    reference_sha256: str | None = None  # the raster it was matched against (render, mosaic)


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
    hop: int = 1  # intra: 1 leans on a seed, 2 on a photo recovered at hop 1 (ADR-065)
    mosaic: tuple[str, ...] = ()  # intra: other photos whose renders join the reference

    @property
    def leans_on(self) -> tuple[str, ...]:
        """The photos whose renders made the reference of an intra edge."""
        return (self.target, *self.mosaic)

    @property
    def verified(self) -> bool:
        return self.state == "verified"


@dataclass(frozen=True)
class GraphProfile:
    """How far and how much to search (ADR-063, ADR-065): hops (1 or 2), the choice among a
    dependent's attempts, the attempts per photo and in all (None: no limit), and whether a
    mosaic of neighbours may be tried as one reference."""

    max_depth: int = 1
    choice: str = "transfer_error_then_coverage"
    attempts_per_photo: int = 3
    attempts_total: int | None = None
    mosaic: bool = False

    def __post_init__(self) -> None:
        if self.max_depth not in (1, 2):
            raise GraphError("perfil do grafo: max_depth 1 ou 2 (ADR-065)")
        if self.choice not in CHOICES:
            raise GraphError(f"perfil do grafo: escolha desconhecida {self.choice!r}")
        if self.attempts_per_photo < 1 or (self.attempts_total or 0) < 0:
            raise GraphError("perfil do grafo: orçamento de tentativas inválido")


SOURCES = ("overlap", "provisional")
SEARCH_STATES = ("tried", "incompatible", "not_examined")


@dataclass(frozen=True)
class Candidate:
    """A neighbour considered for a dependent (ADR-065, REQ-DIS-002): where it came from
    (its probable area overlaps the dependent's; the provisional components link them),
    the provisional score and the overlap, and what was done: `tried` (an intra edge says
    how it went), `incompatible` (with why: never to be tried) or `not_examined` (the
    budget ran out first: it may be tried by a widened retry)."""

    node: str
    sources: tuple[str, ...]
    score: float | None
    overlap: float | None
    state: str
    reason: str | None = None

    def __post_init__(self) -> None:
        if not self.sources or not set(self.sources) <= set(SOURCES):
            raise GraphError(f"candidata {self.node}: fonte desconhecida ou ausente")
        if self.state not in SEARCH_STATES:
            raise GraphError(f"candidata {self.node}: estado desconhecido {self.state!r}")
        if (self.state == "tried") != (self.reason is None):
            raise GraphError(f"candidata {self.node}: só a tentada fica sem motivo")
