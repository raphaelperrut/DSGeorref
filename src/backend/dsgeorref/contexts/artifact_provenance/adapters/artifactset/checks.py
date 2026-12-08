"""The validators of the validation profiles (EPIC-046 Lote 2, SPEC-005 §31).

Each validator a profile names is run on the staged file and its descriptor; HARD
problems stop the publication, SOFT ones are reported. A validator without an
implementation here is a HARD problem: a profile is never half applied.
"""

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ...domain import artifactset as ast
from .ports import Ports
from .verifying import file_sha256

Check = Callable[[Path, Mapping[str, Any], Mapping[str, Any], Ports], list[str]]
MAGIC = {"image/png": (b"\x89PNG\r\n\x1a\n",), "image/jpeg": (b"\xff\xd8\xff",)}


def _no_constant(name: str) -> Any:
    raise ValueError(f"constante JSON não permitida: {name}")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_no_constant)


def _size(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    return [] if path.stat().st_size == d["size_bytes"] else ["tamanho relido diferente"]


def _sha(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    return [] if file_sha256(path) == d["sha256"] else ["SHA-256 relido diferente"]


def _readable(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    if ports.describe is None:
        return ["sem leitor de raster nesta instância"]
    ports.describe(path)
    return []


def _roundtrip(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    if ports.describe is None or d.get("geospatial") is None:
        return ["sem leitor de raster ou sem metadados geoespaciais"]
    wrong = ast.mismatches(d["geospatial"], ports.describe(path))
    return [f"{', '.join(wrong)}: declarado ≠ relido do arquivo"] if wrong else []


def _cog(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    return ["sem validador de COG"] if ports.cog_problems is None else ports.cog_problems(path)


def _compression(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    if ports.compression is None:
        return ["sem leitor de compressão"]
    name = ports.compression(path)
    return [] if name in p["allowed"] else [f"compressão {name} fora de {', '.join(p['allowed'])}"]


def _classes(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    declared = d.get("properties", {}).get("classes")
    if ports.class_values is None or not isinstance(declared, Mapping):
        return ["sem leitor de valores ou sem classes declaradas em properties.classes"]
    extra = set(ports.class_values(path)) - {int(k) for k in declared}
    return [f"valores fora das classes declaradas: {sorted(extra)}"] if extra else []


def _json(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    if d["media_type"] not in p.get("media_types", ["application/json"]):
        return []
    try:
        _load(path)
    except ValueError as error:
        return [f"JSON inválido: {error}"]
    return []


def _schema(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    name = p.get("schema") or d.get("properties", {}).get("schema")
    reader = ports.parsers.get(str(name))
    if reader is None:
        return [f"sem leitor para o contrato {name!r}: declare properties.schema"]
    try:
        reader(_load(path))
    except ValueError as error:
        return [f"fora do contrato {name}: {error}"]
    return []


def _rendering(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    if d["media_type"] in p["media_types"] and not d.get("lineage_inputs"):
        return ["relatório renderizado sem a fonte em lineage_inputs"]
    return []


def _image(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    head = path.read_bytes()[:16]
    if d["media_type"] == "image/webp":
        return [] if head[:4] == b"RIFF" and head[8:12] == b"WEBP" else ["não é WebP"]
    return (
        [] if head.startswith(MAGIC.get(d["media_type"], (b"\0\0\0\0",))) else ["imagem ilegível"]
    )


def _source(path: Path, d: Mapping[str, Any], p: Mapping[str, Any], ports: Ports) -> list[str]:
    return [] if d.get("lineage_inputs") else ["preview sem a fonte em lineage_inputs"]


CHECKS: dict[str, Check] = {
    "integrity.size": _size,
    "integrity.sha256": _sha,
    "raster.readable": _readable,
    "raster.geospatial_roundtrip": _roundtrip,
    "cog.layout": _cog,
    "cog.compression": _compression,
    "mask.semantic_values": _classes,
    "json.parse": _json,
    "json.schema": _schema,
    "report.rendering_has_source": _rendering,
    "image.decode": _image,
    "preview.declares_source": _source,
}


def run_profile(
    path: Path, descriptor: Mapping[str, Any], profile: ast.Profile, ports: Ports
) -> tuple[list[str], list[str]]:
    """HARD and SOFT problems of the file `path` under `profile`."""
    hard: list[str] = []
    soft: list[str] = []
    for validator in profile.validators:
        check = CHECKS.get(validator.validator_id)
        try:
            found = (
                ["validador sem implementação"]
                if check is None
                else check(path, descriptor, validator.parameters, ports)
            )
        except Exception as error:  # a reader's own failure (rasterio and others) is a problem
            found = [f"{type(error).__name__}: {error}"]
        target = hard if validator.severity == "HARD" else soft
        target += [f"{descriptor['relative_path']}: {validator.validator_id}: {f}" for f in found]
    return hard, soft
