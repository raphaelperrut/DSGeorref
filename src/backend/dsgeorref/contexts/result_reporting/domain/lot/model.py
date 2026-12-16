"""A photo of the lot and what the lot can do with it (ADR-067 D2, EPIC-057).

A photo is usable when the SGV accepted it directly (`direct`), when the Owner approved it as
a reference (`approved`) or when the reference graph recovered it (`graph`). One that is not
usable has a reason: the graph's, when the photo went through the graph; else the one its
ImageResult gives (`sgv_reviewable`, `sgv_rejected:<code>`, `failed:<code>`, `cancelled`,
`unreported`). What the graph and the ImageResult say must agree (fail-closed): a seed was
accepted or approved, an approved photo was sent to review, an accepted photo is a seed.
"""

from dataclasses import dataclass

ORIGINS = ("direct", "approved", "graph")
PRODUCTS = ("orthophoto", "homography")
DIRECT = ("accepted", "reviewable", "rejected", "failed", "cancelled", "unreported")
GRAPH = ("seed", "dependent", "unresolved")


class LotError(ValueError):
    """A lot result that breaks its contract: it is never reported."""


@dataclass(frozen=True)
class Photo:
    """A photo as its ImageResult, the graph and the provisional components put it.

    `direct` is the ImageResult status (or `unreported`); `code` the code of its diagnostic
    (rejected, failed); `graph` the graph's resolution (None: not in the graph); `component`
    the provisional component (None: in none)."""

    image_id: str
    name: str
    relative_path: str
    attempt: str | None
    direct: str
    code: str | None = None
    graph: str | None = None
    approved: bool = False
    via: str | None = None
    graph_reason: str | None = None
    graph_component: str | None = None
    component: str | None = None
    product: str | None = None

    def __post_init__(self) -> None:
        if self.direct not in DIRECT or (self.graph is not None and self.graph not in GRAPH):
            raise LotError(f"foto {self.image_id}: estado desconhecido")
        if self.product is not None and self.product not in PRODUCTS:
            raise LotError(f"foto {self.image_id}: produto desconhecido: {self.product}")
        if (self.direct in ("rejected", "failed")) != (self.code is not None):
            raise LotError(f"foto {self.image_id}: só rejeitada ou falha tem código")
        if self.graph is not None and self.attempt is None:
            raise LotError(f"foto {self.image_id}: no grafo sem tentativa")
        _agree(self)

    @property
    def origin(self) -> str | None:
        if self.graph == "seed":
            return "approved" if self.approved else "direct"
        if self.graph == "dependent":
            return "graph"
        return "direct" if self.graph is None and self.direct == "accepted" else None

    @property
    def usable(self) -> bool:
        return self.origin is not None

    @property
    def reason(self) -> str | None:
        if self.usable:
            return None
        if self.graph == "unresolved":
            return self.graph_reason or "unresolved"
        return {
            "reviewable": "sgv_reviewable",
            "rejected": f"sgv_rejected:{self.code}",
            "failed": f"failed:{self.code}",
        }.get(self.direct, self.direct)

    @property
    def component_id(self) -> str:
        return self.component or f"solo:{self.image_id}"


def _agree(photo: Photo) -> None:
    """The graph and the ImageResult agree (ADR-067 invariants)."""
    graph, direct = photo.graph, photo.direct
    rules = (
        (not photo.approved or (graph == "seed" and direct == "reviewable"),
         "aprovada só como seed revisável"),
        (graph != "seed" or photo.approved or direct == "accepted",
         "seed não aprovada precisa ser aceita pelo SGV"),
        (direct != "accepted" or graph in (None, "seed"), "aceita pelo SGV é seed do grafo"),
        ((graph == "dependent") == (photo.via is not None), "só dependente recuperada tem via"),
        ((graph == "unresolved") == (photo.graph_reason is not None),
         "só foto sem resultado no grafo tem motivo do grafo"),
        (photo.product is None or photo.origin is not None, "só foto utilizável tem produto"),
    )  # fmt: skip
    for ok, problem in rules:
        if not ok:
            raise LotError(f"foto {photo.image_id}: {problem}")
