"""The `provisional-components-profile` 1.0.0 (D3): how much each source weighs, the score a
link needs to join two photos, and the limits of each source. Evidence that was not
examined counts as zero: absence never helps a link. No source alone may reach the
threshold, so two photos are joined only when at least two sources agree."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import ComponentsError
from .model import SOURCES, Link

PROFILE_VERSION = "1.0.0"
KEYS = {
    "schema_version",
    "profile_id",
    "profile_version",
    "provisional",
    "weights",
    "threshold",
    "sequence",
    "metadata",
    "visual",
}


@dataclass(frozen=True)
class ComponentsProfile:
    profile_id: str
    profile_version: str
    weights: tuple[tuple[str, float], ...]
    threshold: float
    max_sequence_gap: int = 2
    min_metadata_confidence: float = 0.2
    visual_budget: int = 0
    thumbnail_px: int = 256

    def __post_init__(self) -> None:
        weights = dict(self.weights)
        if sorted(weights) != sorted(SOURCES) or any(w < 0 for w in weights.values()):
            raise ComponentsError("perfil: um peso não negativo por fonte")
        if abs(sum(weights.values()) - 1.0) > 1e-9 or not 0.0 < self.threshold <= 1.0:
            raise ComponentsError("perfil: pesos somam 1 e o limiar fica entre 0 e 1")
        if any(w >= self.threshold for w in weights.values()):
            raise ComponentsError("perfil: nenhuma fonte sozinha pode alcançar o limiar")
        if self.max_sequence_gap < 1 or not 0.0 <= self.min_metadata_confidence <= 1.0:
            raise ComponentsError("perfil: salto da sequência ou confiança inválidos")
        if self.visual_budget < 0 or not 64 <= self.thumbnail_px <= 1024:
            raise ComponentsError("perfil: orçamento visual ou miniatura inválidos")

    def score(self, link: Link) -> float:
        weights = dict(self.weights)
        return round(sum(weights[c.source] * c.value for c in link.clues), 6)

    def joins(self, link: Link) -> bool:
        """A link joins its photos with no conflict and a score at the threshold."""
        return not link.conflict and self.score(link) >= self.threshold


def parse_profile(document: Mapping[str, Any]) -> ComponentsProfile:
    if set(document) != KEYS or document["schema_version"] != PROFILE_VERSION:
        raise ComponentsError("perfil: campos ou versão inesperados")
    if document["provisional"] is not True:
        raise ComponentsError("perfil: componentes são sempre provisórios")
    try:
        return ComponentsProfile(
            str(document["profile_id"]),
            str(document["profile_version"]),
            tuple((str(k), float(v)) for k, v in document["weights"].items()),
            float(document["threshold"]),
            int(document["sequence"]["max_gap"]),
            float(document["metadata"]["min_confidence"]),
            int(document["visual"]["budget_pairs"]),
            int(document["visual"]["thumbnail_px"]),
        )
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        if isinstance(error, ComponentsError):
            raise
        raise ComponentsError(f"perfil malformado: {error}") from error
