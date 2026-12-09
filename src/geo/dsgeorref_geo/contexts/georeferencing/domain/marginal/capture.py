"""Reviewed marginal metadata as capture metadata (EPIC-048 Lote 3, REQ-MTD-001, D3).

Only by an explicit command, and only fields a person reviewed: a proposed or rejected
field never leaves the marginal metadata. The capture metadata (EPIC-044, 1.0.0) gets:

- `scale_denominator`: the reviewed scale;
- `focal_length_mm`: the reviewed focal length;
- `scan_dpi`: only what the operator gives (the margins do not say how the photo was
  scanned);
- `flying_height_m`: never. The altitude in a margin is above sea level, and the
  height the scale needs is above the ground: they differ by the terrain, which the
  margins do not give. The altitude goes to the notes;
- `notes`: the identification (frame, roll, flight line, project, date, time, altitude)
  and the SHA-256 of the marginal metadata version it came from.

Even then the capture metadata decides nothing: the output resolution is measured on the
photo through its homography, and a divergence with the capture metadata is only a
warning (EPIC-044).
"""

from collections.abc import Mapping
from typing import Any

from ..homography.errors import GeoreferencingError
from ..output.capture import CAPTURE_SCHEMA_VERSION, KEYS, parse_capture
from .document import parse_metadata

TO_CAPTURE = {"scale": "scale_denominator", "focal_length_mm": "focal_length_mm"}
NOTES = (
    ("photo_number", "foto {}"),
    ("roll", "rolo {}"),
    ("flight_line", "faixa {}"),
    ("project", "projeto {}"),
    ("date", "data {}"),
    ("time", "hora {}"),
    ("altitude_m", "altitude {} m (não usada como altura de voo)"),
)


class NothingReviewed(GeoreferencingError):
    """No field was reviewed: nothing may become capture metadata."""


def capture_from(
    document: Mapping[str, Any], sha256: str, scan_dpi: float | None = None
) -> tuple[dict[str, Any], list[str], list[str]]:
    """The capture metadata of the reviewed fields of `document` (a marginal-metadata
    file whose SHA-256 is `sha256`), the fields used and the fields left out."""
    parse_metadata(document)
    reviewed = {f["name"]: f["value"] for f in document["fields"] if f["status"] == "reviewed"}
    left = sorted({f["name"] for f in document["fields"] if f["status"] != "reviewed"})
    if not reviewed:
        raise NothingReviewed("nenhum campo revisado: revise antes de usar os metadados")
    numbers = {key: reviewed.get(name) for name, key in TO_CAPTURE.items()}
    said = [text.format(reviewed[name]) for name, text in NOTES if name in reviewed]
    free = [
        str(f["value"])
        for f in document["fields"]
        if f["status"] == "reviewed" and f["name"] == "free_text"
    ]
    notes = "; ".join([*said, *free, f"metadados marginais {sha256}"])
    values = {
        "schema_version": CAPTURE_SCHEMA_VERSION,
        **numbers,
        "scan_dpi": scan_dpi,
        "flying_height_m": None,
        "camera": None,
        "notes": notes,
    }
    capture = {key: values[key] for key in KEYS}
    parse_capture(capture)
    used = sorted(name for name in reviewed if name in TO_CAPTURE)
    return capture, used, left
