"""Capture metadata of a photo (EPIC-044 Lote 1): what the operator may know about the
flight and the scan, every field optional.

None of it decides the output resolution: that is measured on the photo itself, through
its homography, so a photo scanned again at more DPI gets a finer output on its own. When
enough is known, the metadata predicts the GSD the scan should have, and the output grid
compares it with the measured one: a large divergence is a warning (wrong photo, wrong
DPI noted), never a silent correction.

Expected GSD (metres per scanned pixel) = scale denominator x 0.0254 / DPI, with the scale
taken from the metadata or, failing that, from flying height / focal length.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError

CAPTURE_SCHEMA_VERSION = "1.0.0"
INCH_M = 0.0254
NUMBERS = ("scale_denominator", "scan_dpi", "focal_length_mm", "flying_height_m")
KEYS = ("schema_version", *NUMBERS, "camera", "notes")


@dataclass(frozen=True)
class CaptureMetadata:
    scale_denominator: float | None = None
    scan_dpi: float | None = None
    focal_length_mm: float | None = None
    flying_height_m: float | None = None
    camera: str | None = None
    notes: str | None = None

    def scale(self) -> float | None:
        if self.scale_denominator is not None:
            return self.scale_denominator
        if self.flying_height_m is not None and self.focal_length_mm is not None:
            return self.flying_height_m / (self.focal_length_mm / 1000.0)
        return None

    def expected_gsd_m(self) -> float | None:
        """The GSD the scan should have, or None when the metadata cannot tell."""
        scale = self.scale()
        if scale is None or self.scan_dpi is None:
            return None
        return scale * INCH_M / self.scan_dpi


def _positive(document: Mapping[str, Any], key: str) -> float | None:
    value = document[key]
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise GeoreferencingError(f"metadados de captura: {key} deve ser positivo ou null")
    return float(value)


def _text(document: Mapping[str, Any], key: str) -> str | None:
    value = document[key]
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise GeoreferencingError(f"metadados de captura: {key} deve ser texto ou null")
    return value


def parse_capture(document: Any) -> CaptureMetadata:
    if not isinstance(document, Mapping) or set(document) != set(KEYS):
        raise GeoreferencingError(f"metadados de captura: chaves devem ser {', '.join(KEYS)}")
    if document["schema_version"] != CAPTURE_SCHEMA_VERSION:
        raise GeoreferencingError(f"metadados de captura: versão deve ser {CAPTURE_SCHEMA_VERSION}")
    values = {key: _positive(document, key) for key in NUMBERS}
    return CaptureMetadata(
        **values, camera=_text(document, "camera"), notes=_text(document, "notes")
    )
