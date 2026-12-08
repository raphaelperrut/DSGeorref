"""The kind registry and the validation profiles, as versioned in `contracts/artifacts`.

The registry's authority is `artifact-kind-registry.yaml`; the runtime reads its JSON
form (`artifact-kind-registry.json`), which a test keeps identical to the YAML, so the
product needs no YAML parser. Profiles are one JSON per profile in `profiles/`.
"""

import json
from pathlib import Path

from ...domain import artifactset as ast

ROOT = Path(__file__).resolve().parents[7]
CONTRACTS = ROOT / "contracts/artifacts"


def load_registry(folder: Path = CONTRACTS) -> dict[str, ast.Kind]:
    text = (folder / "artifact-kind-registry.json").read_text(encoding="utf-8")
    return ast.parse_registry(json.loads(text))


def load_profiles(kinds: dict[str, ast.Kind], folder: Path = CONTRACTS) -> dict[str, ast.Profile]:
    profiles: dict[str, ast.Profile] = {}
    for path in sorted((folder / "profiles").glob("AVP-*.json")):
        profile = ast.parse_profile(json.loads(path.read_text(encoding="utf-8")), kinds)
        if profile.profile_id in profiles or path.stem != profile.profile_id:
            raise ast.ArtifactSetError(
                "MANIFEST_INVALID", f"perfil repetido ou mal nomeado: {path.name}"
            )
        profiles[profile.profile_id] = profile
    return profiles
