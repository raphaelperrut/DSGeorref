"""The radiometric recipe of each alternative source (EPIC-059 Lote 3, ADR-068 D7).

`reference-recipes` 1.0.0 says, for each source whose scenes may stand in for the CBERS-4A
as the reference of a photo, how a chosen scene becomes a reference raster:
- `bands`: the grey is the weighted sum of visible bands only, never the near infrared:
  each band is a band of the scene's own file (`siblings` empty) or of a sibling file,
  named by replacing in the scene's file name the first `from` of `siblings` it contains
  by its `to` (the green of a Landsat next to its red: `_SR_B3.` → `_SR_B2.`);
- `stretch`: the percentiles of the valid pixels that go to 1 and 255 (0 is nodata);
- `source`: the corpus source the references are declared under (kind, provider,
  custodian, rights), as `corpus-manifest` asks.
The CLAHE (ADR-068 D7, "depois, CLAHE") is the one of the matching profile's preparation,
applied to both images when they are matched; it is not applied twice.
`margin_m` grows each photo's area (with its uncertainty) before the scene is cropped.
Since 1.1.0 (Lote 6a, D11-D12), `bridge.buffer_m`: the margin, in metres, around the scene's
approximate position (its grid or its control points) with which the CBERS-4A of the lot
is cut to match the scene first; larger than the source's position error.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..search import SearchError
from ..search.fields import ID, field, number, text
from .errors import SceneError

RECIPES_VERSIONS = ("1.0.0", "1.1.0")  # 1.1.0: bridge.buffer_m (EPIC-059 Lote 6a)
KINDS = ("reference_satellite", "alternative_historical_satellite")
RIGHTS = ("license", "owner", "access_basis", "known_restrictions", "attribution")
PIECE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")


@dataclass(frozen=True)
class Band:
    weight: float
    band: int  # 1-based, in its file
    siblings: tuple[tuple[str, str], ...]  # empty: the scene's own file


@dataclass(frozen=True)
class Recipe:
    source_id: str
    bands: tuple[Band, ...]
    stretch: tuple[float, float]
    source: dict[str, Any]  # the corpus-manifest source, without source_id
    bridge_buffer_m: float | None = None  # 1.1.0: around the scene, for the CBERS-4A cut


@dataclass(frozen=True)
class Recipes:
    recipes_id: str
    margin_m: float
    recipes: dict[str, Recipe]


def sibling(name: str, band: Band) -> str:
    """The file name of a band, from the scene's file name (SceneError when no rule fits)."""
    if not band.siblings:
        return name
    for old, new in band.siblings:
        if old in name:
            return name.replace(old, new, 1)
    raise SceneError(f"{name}: nenhuma regra de banda irmã se aplica a este nome")


def _piece(value: Any) -> bool:
    return isinstance(value, str) and PIECE.match(value) is not None


def _band(raw: Any, where: str) -> Band:
    pairs = field(raw, "siblings", list, where)
    if not all(
        isinstance(p, list)
        and len(p) == 2
        and all(isinstance(s, str) and PIECE.match(s) for s in p)
        for p in pairs
    ):
        raise SearchError(f"{where}: siblings é uma lista de pares [de, para]")
    index = field(raw, "band", int, where)
    if index < 1:
        raise SearchError(f"{where}: band começa em 1")
    weight = number(raw, "weight", where, 0, 1)
    if not weight > 0:
        raise SearchError(f"{where}: weight deve ser positivo")
    return Band(weight, index, tuple((a, b) for a, b in pairs))


def _source(raw: Any, where: str) -> dict[str, Any]:
    kind = text(raw, "kind", where)
    if kind not in KINDS:
        raise SearchError(f"{where}: kind deve ser um de {', '.join(KINDS)}")
    rights = field(raw, "rights", Mapping, where)
    return {
        "kind": kind,
        "provider": text(raw, "provider", where),
        "custodian": text(raw, "custodian", where),
        "rights": {k: text(rights, k, f"{where}.rights") for k in RIGHTS},
    }


def _buffer(raw: Any, where: str, version: str) -> float | None:
    if version == "1.0.0":
        return None
    bridge = field(raw, "bridge", Mapping, where)
    return number(bridge, "buffer_m", f"{where}.bridge", 0, 5e4)


def _recipe(raw: Any, where: str, version: str) -> Recipe:
    bands = [
        _band(b, f"{where}.bands[{i}]") for i, b in enumerate(field(raw, "bands", list, where))
    ]
    if not bands or abs(sum(b.weight for b in bands) - 1) > 1e-6:
        raise SearchError(f"{where}: os pesos das bandas somam 1")
    stretch = field(raw, "stretch", list, where)
    numbers = all(isinstance(v, int | float) and not isinstance(v, bool) for v in stretch)
    if len(stretch) != 2 or not numbers or not 0 <= stretch[0] < stretch[1] <= 100:
        raise SearchError(f"{where}: stretch é [baixo, alto], percentis entre 0 e 100")
    return Recipe(
        text(raw, "source_id", where, ID),
        tuple(bands),
        (float(stretch[0]), float(stretch[1])),
        _source(field(raw, "source", Mapping, where), f"{where}.source"),
        _buffer(raw, where, version),
    )


def _recipes(raw: Any) -> Recipes:
    where = "reference-recipes"
    version = text(raw, "schema_version", where)
    if version not in RECIPES_VERSIONS:
        raise SearchError(f"{where}: schema_version deve ser {' ou '.join(RECIPES_VERSIONS)}")
    found: dict[str, Recipe] = {}
    for index, entry in enumerate(field(raw, "recipes", list, where)):
        recipe = _recipe(entry, f"{where}.recipes[{index}]", version)
        if recipe.source_id in found:
            raise SearchError(f"{where}: fonte repetida: {recipe.source_id}")
        found[recipe.source_id] = recipe
    margin = number(raw, "margin_m", where, 0, 1e5)
    return Recipes(text(raw, "recipes_id", where), margin, found)


def parse_recipes(raw: Any) -> Recipes:
    """The recipes, fail-closed."""
    try:
        return _recipes(raw)
    except SearchError as error:
        raise SceneError(str(error)) from error
