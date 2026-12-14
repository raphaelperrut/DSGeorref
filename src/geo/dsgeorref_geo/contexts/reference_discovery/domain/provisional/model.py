"""Provisional spatial components (EPIC-054, ADR-064, REQ-DIS-001): what a photo, a clue, a
link and a person's correction are.

A clue is what one source of evidence says about two photos being neighbours, from 0 (no
sign) to 1 (strong sign): the file name sequence, the marginal metadata, the probable areas
of their candidates, or visual similarity. A clue may also say the two are in conflict (the
metadata reads a different flight), which keeps them apart whatever the rest says. A link
gathers the clues of one pair. None of this is geometric proof: a link never becomes an
edge of the reference graph (ADR-063) nor a reason to accept anything.
"""

from dataclasses import dataclass

from .errors import ComponentsError

SOURCES = ("sequence", "metadata", "footprint", "visual")
CORRECTIONS = ("merge", "split", "move", "not_neighbours")


@dataclass(frozen=True)
class Photo:
    node_id: str  # the pair id of the run, or the asset id when built from the manifest
    asset_id: str
    name: str  # the photo's file name, for people


@dataclass(frozen=True)
class Clue:
    source: str
    value: float
    conflict: bool
    detail: str

    def __post_init__(self) -> None:
        if self.source not in SOURCES:
            raise ComponentsError(f"pista de fonte desconhecida {self.source!r}")
        if not 0.0 <= self.value <= 1.0:
            raise ComponentsError(f"pista {self.source}: valor fora de 0 a 1")
        if self.conflict and self.value != 0.0:
            raise ComponentsError(f"pista {self.source}: conflito com valor diferente de 0")


@dataclass(frozen=True)
class Link:
    a: str
    b: str
    clues: tuple[Clue, ...]

    def __post_init__(self) -> None:
        if not self.a < self.b:
            raise ComponentsError(f"ligação {self.a}-{self.b}: fotos fora de ordem ou iguais")
        sources = [c.source for c in self.clues]
        if not sources or len(set(sources)) != len(sources):
            raise ComponentsError(f"ligação {self.a}-{self.b}: sem pista ou fonte repetida")

    @property
    def pair(self) -> frozenset[str]:
        return frozenset((self.a, self.b))

    @property
    def conflict(self) -> bool:
        return any(c.conflict for c in self.clues)


@dataclass(frozen=True)
class Correction:
    """A person's correction (D7): `merge` and `not_neighbours` name two photos, `split` the
    photos that leave their component together, `move` one photo and the photo it goes
    beside (`to`). Who, when and why are kept; each correction makes a new version."""

    kind: str
    nodes: tuple[str, ...]
    to: str | None
    by: str
    at: str
    reason: str

    def __post_init__(self) -> None:
        if self.kind not in CORRECTIONS:
            raise ComponentsError(f"correção desconhecida {self.kind!r}")
        if not (self.by.strip() and self.at.strip() and self.reason.strip()):
            raise ComponentsError(f"correção {self.kind}: falta quem, quando ou o motivo")
        if len(set(self.nodes)) != len(self.nodes) or not self.nodes:
            raise ComponentsError(f"correção {self.kind}: fotos repetidas ou ausentes")
        if not self._shape_ok():
            raise ComponentsError(f"correção {self.kind}: fotos ou destino em número errado")

    def _shape_ok(self) -> bool:
        if self.kind == "move":
            return len(self.nodes) == 1 and self.to is not None and self.to not in self.nodes
        if self.to is not None:
            return False
        return len(self.nodes) == 2 if self.kind != "split" else True
