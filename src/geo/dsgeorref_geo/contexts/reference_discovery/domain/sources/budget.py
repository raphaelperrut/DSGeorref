"""The download budget of one run (EPIC-027 Lote 3, ADR-047): how many downloads and
how many bytes a run may still spend. It only shrinks; an exhausted budget refuses."""

from dataclasses import dataclass

from .errors import SourceError


@dataclass
class Budget:
    downloads: int
    bytes: int

    def __post_init__(self) -> None:
        if self.downloads < 0 or self.bytes < 0:
            raise SourceError("orçamento não pode ser negativo")

    def spend(self, size: int) -> None:
        if self.downloads < 1 or size > self.bytes:
            raise SourceError("orçamento da execução esgotado")
        self.downloads -= 1
        self.bytes -= size
