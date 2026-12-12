"""The camera profile (EPIC-111 Lote 1, ADR-062, REQ-ORT-001; decision D3 of the Owner).

`camera-profile` 1.0.0 says how a scanned aerial photo was taken: which camera, and where
its focal length comes from.
- `fixed`: the focal length in millimetres and the scan resolution in dots per inch give the
  focal length in pixels, with nothing estimated. The AST-10 profile (`ast10-kc1b`: Fairchild
  KC-1B, Planigon lens, 152.4 mm, scanned at 600 dpi) gives 3600 px.
- `estimated`: a collection of another survey does not inherit those values. The focal
  length is estimated from its own photos, within `min_px` and `max_px`.
The principal point is the centre of the image (pixel as area, ADR-041: column W/2, row
H/2), with no lens distortion. The fiducial marks are not measured yet (a later epic).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError
from ..homography.fields import choice, field, number, section

CAMERA_PROFILE_VERSION = "1.0.0"
KEYS = {"schema_version", "profile_id", "name", "focal", "principal_point", "distortion"}
MM_PER_INCH = 25.4


@dataclass(frozen=True)
class CameraProfile:
    profile_id: str
    name: str
    mode: str  # fixed | estimated
    focal_px: float | None  # fixed: derived; estimated: None
    min_px: float
    max_px: float  # for fixed, both equal focal_px

    def principal_point(self, width: int, height: int) -> tuple[float, float]:
        return width / 2.0, height / 2.0


def _focal(record: Mapping[str, Any], where: str) -> tuple[str, float | None, float, float]:
    mode = choice(record, "mode", where, ("fixed", "estimated"))
    if mode == "fixed":
        if set(record) != {"mode", "focal_mm", "scan_dpi"}:
            raise GeoreferencingError(f"{where}: fixed exige exatamente focal_mm e scan_dpi")
        focal_mm = number(record, "focal_mm", where, 0.0, 1000.0, open_low=True)
        dpi = number(record, "scan_dpi", where, 0.0, 10000.0, open_low=True)
        pixels = focal_mm * dpi / MM_PER_INCH
        return mode, pixels, pixels, pixels
    if set(record) != {"mode", "min_px", "max_px"}:
        raise GeoreferencingError(f"{where}: estimated exige exatamente min_px e max_px")
    low = number(record, "min_px", where, 0.0, 1e6, open_low=True)
    high = number(record, "max_px", where, low, 1e6)
    return mode, None, low, high


def parse_camera_profile(document: Any) -> CameraProfile:
    w = "perfil de câmera"
    if not isinstance(document, Mapping) or set(document) != KEYS:
        raise GeoreferencingError(f"{w}: chaves devem ser exatamente {', '.join(sorted(KEYS))}")
    if document["schema_version"] != CAMERA_PROFILE_VERSION:
        raise GeoreferencingError(f"{w}: schema_version deve ser {CAMERA_PROFILE_VERSION}")
    profile_id = field(document, "profile_id", str, w)
    name = field(document, "name", str, w)
    if not profile_id.strip() or not name.strip():
        raise GeoreferencingError(f"{w}: profile_id e name não podem ser vazios")
    if document["principal_point"] != "center" or document["distortion"] is not None:
        raise GeoreferencingError(f"{w}: principal_point deve ser center e distortion null")
    mode, focal_px, low, high = _focal(section(document, "focal", w), f"{w}.focal")
    return CameraProfile(profile_id, name, mode, focal_px, low, high)
