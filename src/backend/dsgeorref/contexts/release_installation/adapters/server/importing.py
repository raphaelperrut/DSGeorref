"""`ops server-import`: a lot made outside this server appears in it, with nothing processed again
(ADR-091). It runs on the server's own computer, with the server on or off."""

import json
from collections.abc import Callable, Mapping
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from dsgeorref.contexts.release_installation.domain.server.config import SetupError

from . import serving
from .installing import installed

LOTS = "dsgeorref.contexts.job_orchestration"
WORKSPACE = "dsgeorref.contexts.project_workspace.adapters.catalog"
PROJECTS = "dsgeorref_geo.contexts.georeferencing.domain.camera"
ROOT = Path(__file__).resolve().parents[7]
Say = Callable[[str], None]


def _camera(folder: Path, wanted: list[Mapping[str, Any]], given: Path | None) -> Path | None:
    """The project of the camera and the terrain, which redoing a photo needs. It is found by
    what the photos say they used; without it, only redoing them is not possible."""
    if given is not None:
        if not given.is_file():
            raise SetupError("import_camera", path=given)
        return given.resolve()
    for place in (folder / "projetos", ROOT / "projetos"):
        for path in sorted(place.glob("*.json")):
            try:
                found = import_module(PROJECTS).parse_georef_project(
                    json.loads(path.read_text(encoding="utf-8"))
                )
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if {"camera": found.camera_sha256, "terrain": found.mirror_sha256} in wanted:
                return path.resolve()
    return None


def _who(composed: Any, name: str) -> tuple[UUID, UUID]:
    """The project, which a person made on the screen, and the administrator."""
    with composed.contexts[WORKSPACE].uow() as store:
        project = store.get("projects", {"name": name})
    if project is None:
        raise SetupError("import_project", name=name)
    with composed.tx.access.uow() as store:
        state = store.get("bootstrap", {"singleton": True})
    return project["id"], state["administrator_id"]


def _asked(given: Mapping[str, Any], found: Any) -> dict[str, Any]:
    """What the folder does not say, the person does."""
    told = {
        "name": given["name"].strip(),
        "gsd_m": given.get("gsd_m") or found.gsd_m,
        "decade": given.get("decade") or found.decade,
        "photo_type": given.get("photo_type") or "ast10",
    }
    for field, option in (("gsd_m", "--gsd-m"), ("decade", "--decade")):
        if told[field] is None:
            raise SetupError("import_say", option=option)
    return told


def bring(folder: Path, given: Mapping[str, Any], say: Say) -> dict[str, Any]:
    """`given`: lot (its folder), project, name, photos, cascade, and what the folder may not
    say: gsd_m, decade, photo_type, camera."""
    config, secrets = installed(folder)
    composed = serving.composition(folder, config, secrets, None)
    adapters = f"{LOTS}.adapters.lots"
    files, entering = (import_module(f"{adapters}.importing"),
                       import_module(f"{LOTS}.application.lots.bringing"))  # fmt: skip
    refused: Any = import_module(f"{LOTS}.domain.lots.model").LotError
    uow = import_module(f"{adapters}.postgres").PostgresLotUnitOfWork(composed.tx.access.uow.dsn)
    output, lot_id = Path(given["lot"]).resolve(), uuid4()
    try:
        say("look")
        found = files.examine(output, given["cascade"], Path(given["photos"]).resolve())
        asked = _asked(given, found)
        project, actor = _who(composed, given["project"])
        entering.free(uow, project, asked, str(output))
        camera = _camera(folder, list(files.cameras(found)), given.get("camera"))
        say("folder")
        files.prepare(found, lot_id, f"{given['project']} {asked['name']}", camera)
        delivery: Any = import_module(f"{adapters}.delivery")
        made = import_module(f"{adapters}.reviewed").export(output)
        photos = delivery.photos(str(output)) if made else None
        if not photos or sum(p["file"] is not None for p in photos) != found.delivered:
            raise SetupError("import_output", path=output / "registro.txt")
        say("enter")
        lot = entering.enter(uow, lot_id, project, actor, asked | {
            "photos_path": str(found.photos_from), "photos": found.photos,
            "output_path": str(output), "positioned": found.positioned,
            "delivered": found.delivered, "ended_at": found.ended_at})  # fmt: skip
        places = import_module(f"{adapters}.output").photos
        import_module(f"{LOTS}.application.lots.keeping").LotKeeper(uow, delivery, places).of([lot])
    except files.ImportRefused as error:
        raise SetupError(error.code, **error.values) from None
    except refused as error:
        codes = {"transition_not_allowed": "import_there", "duplicate": "import_name",
                 "invalid_input": "import_value"}  # fmt: skip
        raise SetupError(codes.get(error.code, "import_database"), name=given["name"],
                         path=output, field=error.field) from None  # fmt: skip
    return {
        "ok": True,
        "address": f"{config.origin}/",
        "lot_id": str(lot_id),
        "photos": found.photos,
        "delivered": found.delivered,
        "to_review": sum(p["state"] == "review" for p in photos),
        "camera": str(camera) if camera else None,
    }
