"""Import the marking page's output into ground-truth files (EPIC-021 Lote 2).

The page used in spike #1127 saves, per pair, the points as target pixels (`foto`) and
reference map coordinates (`ref_utm`, already in the reference CRS through the crop's
geotransform); `pares.json` carries the target size. `gcp_document` builds the
`gcp-set` 1.0.0 document of one pair and refuses it unless it is valid ground truth.
"""

from collections.abc import Mapping
from typing import Any

from ...domain.corpus import CorpusError
from ...domain.corpus.gcp import gcp_violations, parse_gcp_set
from ...domain.corpus.records import GCP_SCHEMA_VERSION


def gcp_document(
    marked: Mapping[str, Any],
    pair: Mapping[str, Any],
    ids: Mapping[str, str],
    created: str,
) -> dict[str, Any]:
    """`ids`: gcp_set_id, target_asset_id, target_sha256, reference_asset_id,
    reference_sha256 and crs of the corpus entry this pair becomes."""
    width, height = pair["foto_px"]
    document = {
        "schema_version": GCP_SCHEMA_VERSION,
        "gcp_set_id": ids["gcp_set_id"],
        "target": {
            "asset_id": ids["target_asset_id"],
            "sha256": ids["target_sha256"],
            "width": int(width),
            "height": int(height),
            "pixel_space": "column_row_from_top_left_corner",
        },
        "reference": {
            "asset_id": ids["reference_asset_id"],
            "sha256": ids["reference_sha256"],
            "crs": ids["crs"],
            "axis_order": "easting_northing",
            "unit": "metre",
        },
        "method": "manual_homologous",
        "author_role": "owner",
        "created": created,
        "points": [
            {
                "point_id": int(p["id"]),
                "target_px": list(p["foto"]),
                "reference_xy": list(p["ref_utm"]),
            }
            for p in marked["pontos"]
        ],
    }
    problems = gcp_violations(parse_gcp_set(document))
    if problems:
        raise CorpusError("; ".join(problems))
    return document
