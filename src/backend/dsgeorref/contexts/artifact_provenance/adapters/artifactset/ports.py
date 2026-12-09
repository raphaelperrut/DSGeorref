"""What the ArtifactSet publisher borrows from the other contexts (EPIC-046, decision D2).

BC-013 does not read rasters nor judge SGV reports: it is given, as ports, an independent
reader of rasters, the COG layout check, the compression and pixel values of a raster
(BC-006) and the readers of the documents some profiles name (the SGV report of BC-007,
the marginal metadata of BC-006; provenance is BC-013's own). Without the geo stack every
geospatial check fails closed.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import Any

from ...domain import provenance as prov

GEO = "dsgeorref_geo.contexts.georeferencing.adapters.output.describing"
SGV = "dsgeorref_geo.contexts.geometric_quality.adapters.publication.sgv"
MARGINAL = "dsgeorref_geo.contexts.georeferencing.adapters.marginal.publishing"
SGV_SCHEMA, PROVENANCE_SCHEMA = "sgv-verdict/2.0.0", "provenance/1.0.0"
MARGINAL_SCHEMA = "marginal-metadata/1.0.0"


def _provenance(document: Any) -> Mapping[str, Any]:
    return {"artifact_set_id": prov.parse_provenance(document).artifact_set_id}


@dataclass(frozen=True)
class Ports:
    describe: Callable[[Path], Mapping[str, Any]] | None = None
    cog_problems: Callable[[Path], list[str]] | None = None
    compression: Callable[[Path], str] | None = None
    class_values: Callable[[Path], list[int]] | None = None
    parsers: Mapping[str, Callable[[Any], Mapping[str, Any]]] = field(
        default_factory=lambda: {PROVENANCE_SCHEMA: _provenance}
    )


def load_ports() -> Ports:
    """The ports this instance can give: everything with the geo stack, none without."""
    try:
        geo, sgv, marginal = import_module(GEO), import_module(SGV), import_module(MARGINAL)
    except ImportError:
        return Ports()
    return Ports(
        geo.describe,
        geo.cog_problems,
        geo.compression,
        geo.class_values,
        {
            PROVENANCE_SCHEMA: _provenance,
            SGV_SCHEMA: sgv.parse_sgv,
            MARGINAL_SCHEMA: marginal.parse_for_publication,
        },
    )
