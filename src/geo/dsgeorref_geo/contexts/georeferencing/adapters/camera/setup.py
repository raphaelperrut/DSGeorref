"""`dsgeorref ops project-setup OUT [answers]` (EPIC-111 Lote 3, ADR-062, D3; E1, E2).

The first interaction of a georeferencing project. What is not given as an option is asked
(`ask(question, default)`; with no terminal, a question without default stops the command):
1. the project's name;
2. which project: `ast10` takes the AST-10 camera profile (Fairchild KC-1B, 152.4 mm, 600
   dpi: 3600 px, nothing estimated); `other` estimates the focal length from the photos,
   between two bounds;
3. the folder of the terrain model and its data. FathomDEM comes filled in (its record in
   `infra/sources/fathomdem`). For another model (FABDEM, ANADEM, ...) the user gives its
   name, licence (id and https link), attribution, the factor that turns stored values into
   metres (`/100` divides by 100, as FathomDEM's centimetres need; `*0.5` multiplies),
   nodata, vertical datum, until when the review of its terms holds, commercial use and
   share-alike. The record is written in the folder (`dsgeorref-dem.json`);
4. the folder is indexed as a local mirror (EPIC-058), unless the index already there was
   made for the same record (no second pass over the bytes; `--reindex` forces one).
The project (`georef-project` 1.0.0) embeds the camera profile and the rule of the product
and names the mirror's index by SHA-256. Nothing is downloaded.
Exit 0 written; 3 written, with files of the terrain model left out of the index; 1 an
answer is missing or unusable.
"""

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.adapters.sources.mirror_commands import (
    source_index_file,
)
from dsgeorref_geo.contexts.reference_discovery.domain.sources import (
    SourceError,
    parse_capabilities,
    parse_mirror,
)

from ...domain import camera as cam
from ...domain.homography.errors import GeoreferencingError

Ask = Callable[[str, str | None], str]
OK, PARTIAL, UNUSABLE = 0, 3, 1
AST10 = "infra/cameras/ast10-kc1b.json"
FATHOM = "infra/sources/fathomdem/provider-capabilities.json"
ORTHO = "infra/ortho-profiles/ortorretificacao-0.5.0.json"  # EPIC-112: relief from 150 m
RECORD, INDEX = "dsgeorref-dem.json", "dsgeorref-mirror.json"
DIVIDE = re.compile(r"^\s*(?:/|÷|dividir por|divide by)\s*([0-9.,eE+-]+)\s*$", re.IGNORECASE)
MULTIPLY = re.compile(
    r"^\s*(?:\*|x|\u00d7|multiplicar por|multiply by)?\s*([0-9.,eE+-]+)\s*$", re.IGNORECASE
)


def slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:60] or "mdt"


def scale_of(factor: str) -> float:
    """'/100' or 'dividir por 100' gives 0.01; '*0.5', 'x0.5' or '0.5' gives 0.5."""
    for pattern, divide in ((DIVIDE, True), (MULTIPLY, False)):
        found = pattern.match(factor)
        if found:
            value = float(found.group(1).replace(",", "."))
            if value <= 0:
                break
            return 1.0 / value if divide else value
    raise GeoreferencingError(f"fator inválido: {factor!r} (use /100, *0.01 ou 0.01)")


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _choice(answer: str, options: Mapping[str, str], what: str) -> str:
    key = answer.strip().lower()
    if key not in options:
        raise GeoreferencingError(f"{what}: escolha uma de {', '.join(sorted(options))}")
    return options[key]


def _camera(kind: str, name: str, given: Mapping[str, Any], ask: Ask, root: Path) -> Any:
    if kind == "ast10":
        return _read(root / AST10)
    low = given.get("focal_min") or ask("Focal mínima, em pixels", "1500")
    high = given.get("focal_max") or ask("Focal máxima, em pixels", "8000")
    return {
        "schema_version": "1.0.0",
        "profile_id": f"{slug(name)}-estimada",
        "name": f"{name}: focal estimada das fotos",
        "focal": {"mode": "estimated", "min_px": float(low), "max_px": float(high)},
        "principal_point": "center",
        "distortion": None,
    }


def _nodata(text: str) -> float | None:
    return None if text.strip().lower() in ("", "nenhum", "none", "null") else float(text)


def _other_dem(given: Mapping[str, Any], ask: Ask) -> dict[str, Any]:
    def value(key: str, question: str, default: str | None = None) -> str:
        return str(given.get(key) or ask(question, default))

    name = value("dem_name", "Nome do MDT")
    next_year = date.today().replace(year=date.today().year + 1).isoformat()
    record = {
        "class_id": f"{slug(name)}-elevation",
        "license": {
            "id": value("dem_license_id", "Licença (id, ex. CC-BY-4.0)"),
            "url": value("dem_license_url", "Link da licença (https)"),
        },
        "rights": {
            "attribution": value("dem_attribution", "Texto de atribuição"),
            "commercial_use": value(
                "dem_commercial", "Uso comercial (allowed/forbidden/unknown)", "unknown"
            ),
            "share_alike": value(
                "dem_share_alike", "Derivados com a mesma licença? (s/n)", "n"
            ).lower()
            in ("s", "sim", "y", "yes", "true"),
            "cache": "allowed",
            "transformation": "allowed",
            "valid_until": value(
                "dem_valid_until", "Termos revistos valem até (AAAA-MM-DD)", next_year
            ),
        },
        "encoding": {
            "scale": scale_of(
                value("dem_factor", "Fator para metros (/100 divide; *0.5 multiplica)", "*1")
            ),
            "offset": 0,
            "nodata": _nodata(value("dem_nodata", "Nodata (número ou nenhum)", "nenhum")),
            "unit": "m",
            "vertical_datum": value("dem_datum", "Datum vertical (ex. EGM2008)"),
        },
    }
    return {
        "schema_version": "1.1.0",
        "provider_id": slug(name),
        "provider_version": "1.0.0",
        "name": name,
        "capabilities": {"search": None, "metadata": None, "download": None},
        "asset_classes": [
            {
                "class_id": record["class_id"],
                "cost": "free",
                "authorization": "none",
                "license": record["license"],
                "redistribution": "unknown",
                "data_kind": "elevation",
                "rights": record["rights"],
                "encoding": record["encoding"],
            }
        ],
        "terms_reviewed_at": date.today().isoformat(),
    }


def _dem(folder: Path, given: Mapping[str, Any], ask: Ask, root: Path) -> dict[str, Any]:
    preset = _choice(
        str(given.get("dem_preset") or ask("MDT: 1) FathomDEM (pré-preenchido)  2) outro", "1")),
        {
            "1": "fathomdem",
            "fathomdem": "fathomdem",
            "2": "other",
            "other": "other",
            "outro": "other",
        },
        "MDT",
    )
    capabilities = _read(root / FATHOM) if preset == "fathomdem" else _other_dem(given, ask)
    parse_capabilities(capabilities)  # fails closed before anything is written
    return capabilities


def _index(
    folder: Path, capabilities: dict[str, Any], reindex: bool
) -> tuple[Path, dict[str, Any]]:
    record, index = folder / RECORD, folder / INDEX
    class_id = capabilities["asset_classes"][0]["class_id"]
    if index.is_file() and not reindex:
        try:
            current = _read(index)
            parse_mirror(current)
            if current["capabilities"] == capabilities and current["class_id"] == class_id:
                return index, {"reused": True, "tiles": len(current["tiles"]), "problems": []}
        except (OSError, ValueError):
            pass
    record.write_text(json.dumps(capabilities, indent=2, ensure_ascii=False) + "\n", "utf-8")
    report, code = source_index_file(folder, record, class_id)
    if code == 1:
        raise GeoreferencingError(f"índice do MDT: {'; '.join(report['problems'])}")
    return index, {"reused": False, "tiles": report["tiles"], "problems": report["problems"]}


def _dem_summary(folder: Path, index: Path, capabilities: Mapping[str, Any]) -> dict[str, Any]:
    asset = capabilities["asset_classes"][0]
    encoding = asset["encoding"]
    return {
        "folder": str(folder),
        "mirror": str(index),
        "mirror_sha256": cam_sha(index),
        "provider_id": capabilities["provider_id"],
        "class_id": asset["class_id"],
        "name": capabilities["name"],
        "license": asset["license"]["id"] if asset["license"] else None,
        "attribution": asset["rights"]["attribution"],
        "scale": encoding["scale"],
        "offset": encoding["offset"],
        "nodata": encoding["nodata"],
        "vertical_datum": encoding["vertical_datum"],
    }


def cam_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project_setup_file(
    out: Path, given: Mapping[str, Any], ask: Ask, root: Path = Path(".")
) -> tuple[dict[str, Any], int]:
    """`given`: the options already answered (name, kind, focal_min, focal_max, dem,
    dem_preset, dem_name, dem_license_id, dem_license_url, dem_attribution, dem_factor,
    dem_nodata, dem_datum, dem_valid_until, dem_commercial, dem_share_alike, ortho,
    reindex)."""
    try:
        name = str(given.get("name") or ask("Nome do projeto", None))
        kind = _choice(
            str(given.get("kind") or ask("Projeto: 1) AST-10  2) outro acervo", "1")),
            {"1": "ast10", "ast10": "ast10", "2": "other", "other": "other", "outro": "other"},
            "projeto",
        )
        camera = _camera(kind, name, given, ask, root)
        folder = Path(str(given.get("dem") or ask("Pasta do MDT", None)))
        if not folder.is_dir():
            raise GeoreferencingError(f"pasta do MDT inexistente: {folder}")
        capabilities = _dem(folder, given, ask, root)
        index, indexed = _index(folder, capabilities, bool(given.get("reindex")))
        ortho = _read(Path(given["ortho"]) if given.get("ortho") else root / ORTHO)
        document = {
            "schema_version": cam.GEOREF_PROJECT_VERSION,
            "project_id": slug(name),
            "name": name,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "kind": kind,
            "camera": camera,
            "dem": _dem_summary(folder, index, capabilities),
            "ortho": ortho,
        }
        project = cam.parse_georef_project(document)  # what is written must read back
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", "utf-8")
    except (OSError, ValueError, KeyError) as error:
        return {"ok": False, "problems": [f"configuração inutilizável: {error}"]}, UNUSABLE
    report = {
        "ok": not indexed["problems"],
        "project": str(out),
        "kind": kind,
        "camera": {
            "profile_id": project.camera.profile_id,
            "mode": project.camera.mode,
            "focal_px": project.camera.focal_px,
            "focal_bounds_px": [project.camera.min_px, project.camera.max_px],
        },
        "dem": {**document["dem"], "index_reused": indexed["reused"], "tiles": indexed["tiles"]},
        "ortho": project.ortho.profile_id,
        "problems": indexed["problems"],
    }
    return report, PARTIAL if indexed["problems"] else OK


def no_terminal(question: str, default: str | None) -> str:
    """Without a terminal, a question with a default takes it; one without stops."""
    if default is None:
        raise SourceError(f"falta responder: {question} (passe a opção correspondente)")
    return default
