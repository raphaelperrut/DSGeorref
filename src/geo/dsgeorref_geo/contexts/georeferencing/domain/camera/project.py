"""The georeferencing configuration of a project (EPIC-111 Lote 3, ADR-062, D3; E1 to E3).

`georef-project` 1.0.0 is what `ops project-setup` asks the user on the first interaction
and what the orthorectification commands read with `--project`:
- `kind`: `ast10` (the AST-10 survey: the KC-1B camera profile, fixed focal) or `other`
  (a collection without camera data: the focal length is estimated from its photos);
- `camera`: the camera profile itself (camera-profile 1.0.0);
- `dem`: where the terrain model is (the local mirror's index and its SHA-256, which must
  still match when a command runs) and, for whoever reads the file, its name, licence,
  attribution and encoding (the factor that turns stored values into metres, nodata,
  vertical datum);
- `ortho`: the rule of the product (ortho-profile 1.1.0).
The profiles are embedded, so the file says everything a run used; their SHA-256 is the one
of their canonical JSON (keys sorted, no spaces). The database, the API and a screen come
when georeferencing runs as jobs of a project (E3).
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..homography.errors import GeoreferencingError
from .profile import CameraProfile, parse_camera_profile
from .rule import OrthoProfile, parse_ortho_profile

GEOREF_PROJECT_VERSION = "1.0.0"
KEYS = {"schema_version", "project_id", "name", "created_at", "kind", "camera", "dem", "ortho"}
DEM_KEYS = {
    "folder",
    "mirror",
    "mirror_sha256",
    "provider_id",
    "class_id",
    "name",
    "license",
    "attribution",
    "scale",
    "offset",
    "nodata",
    "vertical_datum",
}
KINDS = ("ast10", "other")


def canonical_sha256(document: Any) -> str:
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class GeorefProject:
    project_id: str
    name: str
    kind: str
    camera: CameraProfile
    camera_sha256: str
    ortho: OrthoProfile
    ortho_document: Mapping[str, Any]
    mirror: Path
    mirror_sha256: str


def parse_georef_project(document: Any) -> GeorefProject:
    w = "projeto de georreferenciamento"
    if not isinstance(document, Mapping) or set(document) != KEYS:
        raise GeoreferencingError(f"{w}: chaves devem ser exatamente {', '.join(sorted(KEYS))}")
    if document["schema_version"] != GEOREF_PROJECT_VERSION:
        raise GeoreferencingError(f"{w}: schema_version deve ser {GEOREF_PROJECT_VERSION}")
    if document["kind"] not in KINDS:
        raise GeoreferencingError(f"{w}: kind deve ser ast10 ou other")
    texts = (document["project_id"], document["name"], document["created_at"])
    if not all(isinstance(t, str) and t.strip() for t in texts):
        raise GeoreferencingError(f"{w}: project_id, name e created_at são obrigatórios")
    camera = parse_camera_profile(document["camera"])
    if (document["kind"] == "ast10") != (camera.mode == "fixed"):
        raise GeoreferencingError(f"{w}: ast10 usa câmera fixed; other, estimated")
    dem = document["dem"]
    if not isinstance(dem, Mapping) or set(dem) != DEM_KEYS:
        raise GeoreferencingError(f"{w}.dem: chaves devem ser {', '.join(sorted(DEM_KEYS))}")
    if not isinstance(dem["mirror"], str) or not isinstance(dem["mirror_sha256"], str):
        raise GeoreferencingError(f"{w}.dem: mirror e mirror_sha256 são obrigatórios")
    return GeorefProject(
        document["project_id"],
        document["name"],
        document["kind"],
        camera,
        canonical_sha256(document["camera"]),
        parse_ortho_profile(document["ortho"]),
        document["ortho"],
        Path(dem["mirror"]),
        dem["mirror_sha256"],
    )
