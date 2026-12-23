"""The OutputProfile (EPIC-044 Lote 1, ADR-042, REQ-OUT-001): how an accepted homography
becomes the georeferenced raster, versioned and hashed.

- resolution: the policy (`native_median`: the median of the photo's own local ground
  sample distance, measured from the homography's Jacobian), the sample lattice, the
  quantum the pixel size is rounded to, the largest reduction and upsampling allowed
  anywhere in the photo, and the tolerance against the GSD the capture metadata predicts;
- grid: pixel as area, origin aligned to a multiple of the pixel, extent the photo's whole
  footprint (never clipped), the delivery CRS (EPSG:4674) and the edge densification;
  since 1.1.0, the CRS of the technical grid (`technical_crs`): the reference's (all that
  1.0.0 knows), or SIRGAS 2000 / UTM in the same zone and the photo's hemisphere;
- resampling: imagery by profile, masks always nearest;
- masks: no nodata value (0 is a valid grey in a historical photo); validity as an internal
  mask and a separate file;
- cog: block, compression (lossless DEFLATE, or JPEG with its quality), overviews.
Nothing is defaulted in code: a field missing or out of range refuses the profile.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError
from ..homography.fields import choice, field, integer, number, section

OUTPUT_PROFILE_SCHEMA_VERSION = "1.1.0"
READ = ("1.0.0", OUTPUT_PROFILE_SCHEMA_VERSION)
REFERENCE, SIRGAS_UTM = "reference", "sirgas2000-utm"
TECHNICAL_CRS = (REFERENCE, SIRGAS_UTM)
POLICIES = ("native_median",)
IMAGERY_RESAMPLING = ("nearest", "bilinear", "cubic", "lanczos")
COMPRESSIONS = ("DEFLATE", "JPEG")
OVERVIEW_RESAMPLING = ("average", "nearest", "cubic")
DELIVERY_CRS = ("EPSG:4674",)
KEYS = (
    "schema_version",
    "profile_id",
    "profile_version",
    "provisional",
    "resolution",
    "grid",
    "resampling",
    "masks",
    "cog",
)


@dataclass(frozen=True)
class Resolution:
    policy: str
    samples_per_side: int
    pixel_quantum_m: float
    max_reduction_ratio: float
    max_upsampling_ratio: float
    expected_gsd_tolerance: float


@dataclass(frozen=True)
class Cog:
    block_px: int
    compression: str
    jpeg_quality: int | None
    overview_min_px: int
    overview_resampling: str


@dataclass(frozen=True)
class OutputProfile:
    profile_id: str
    profile_version: str
    provisional: bool
    resolution: Resolution
    delivery_crs: str
    technical_crs: str  # reference | sirgas2000-utm
    edge_samples: int
    imagery_resampling: str
    cog: Cog
    sha256: str

    def reference(self) -> dict[str, str]:
        return {
            "profile_id": self.profile_id,
            "profile_version": self.profile_version,
            "sha256": self.sha256,
        }


def overview_count(width: int, height: int, minimum_px: int) -> int:
    """Overviews, each half the previous, until the largest side is at most `minimum_px`."""
    size, count = max(width, height), 0
    while size > minimum_px:
        size, count = -(-size // 2), count + 1
    return count


def canonical_digest(document: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON: sorted keys, no spaces, ASCII. The digest a profile
    and a homography candidate are known by."""
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


def _const(record: Any, key: str, value: str, where: str) -> None:
    if field(record, key, str, where) != value:
        raise GeoreferencingError(f"{where}: {key} deve ser {value}")


def _resolution(document: Mapping[str, Any]) -> Resolution:
    w = "perfil de saída.resolution"
    r = section(document, "resolution", w)
    return Resolution(
        policy=choice(r, "policy", w, POLICIES),
        samples_per_side=integer(r, "samples_per_side", w, 3, 257),
        pixel_quantum_m=number(r, "pixel_quantum_m", w, 0.0, 10.0, open_low=True),
        max_reduction_ratio=number(r, "max_reduction_ratio", w, 1.0, 10.0),
        max_upsampling_ratio=number(r, "max_upsampling_ratio", w, 1.0, 10.0),
        expected_gsd_tolerance=number(r, "expected_gsd_tolerance", w, 0.0, 1.0, open_low=True),
    )


def _cog(document: Mapping[str, Any]) -> Cog:
    w = "perfil de saída.cog"
    c = section(document, "cog", w)
    compression = choice(c, "compression", w, COMPRESSIONS)
    quality = c.get("jpeg_quality", "ausente")
    if compression == "JPEG":
        quality = integer(c, "jpeg_quality", w, 1, 100)
    elif quality is not None:
        raise GeoreferencingError(f"{w}: jpeg_quality só existe com JPEG (use null)")
    _const(c, "mask_compression", "DEFLATE", w)
    block = integer(c, "block_px", w, 128, 4096)
    if block & (block - 1):
        raise GeoreferencingError(f"{w}: block_px deve ser potência de 2")
    return Cog(
        block_px=block,
        compression=compression,
        jpeg_quality=quality,
        overview_min_px=integer(c, "overview_min_px", w, 64, 4096),
        overview_resampling=choice(c, "overview_resampling", w, OVERVIEW_RESAMPLING),
    )


def parse_output_profile(document: Any) -> OutputProfile:
    w = "perfil de saída"
    if not isinstance(document, Mapping) or set(document) != set(KEYS):
        raise GeoreferencingError(f"{w}: chaves devem ser exatamente {', '.join(KEYS)}")
    version = choice(document, "schema_version", w, READ)
    grid, masks = section(document, "grid", w), section(document, "masks", w)
    resampling = section(document, "resampling", w)
    for key, value in (("pixel_anchor", "area"), ("alignment", "pixel_multiple")):
        _const(grid, key, value, f"{w}.grid")
    _const(grid, "extent", "full_footprint", f"{w}.grid")
    _const(masks, "nodata", "none", f"{w}.masks")
    _const(masks, "validity", "internal_and_file", f"{w}.masks")
    _const(resampling, "mask", "nearest", f"{w}.resampling")
    technical = REFERENCE
    if version == OUTPUT_PROFILE_SCHEMA_VERSION:
        technical = choice(grid, "technical_crs", f"{w}.grid", TECHNICAL_CRS)
    elif "technical_crs" in grid:
        raise GeoreferencingError(f"{w}.grid: technical_crs só existe desde a 1.1.0")
    return OutputProfile(
        profile_id=field(document, "profile_id", str, w),
        profile_version=field(document, "profile_version", str, w),
        provisional=field(document, "provisional", bool, w),
        resolution=_resolution(document),
        delivery_crs=choice(grid, "delivery_crs", f"{w}.grid", DELIVERY_CRS),
        technical_crs=technical,
        edge_samples=integer(grid, "edge_samples", f"{w}.grid", 2, 4096),
        imagery_resampling=choice(resampling, "imagery", f"{w}.resampling", IMAGERY_RESAMPLING),
        cog=_cog(document),
        sha256=canonical_digest(document),
    )
