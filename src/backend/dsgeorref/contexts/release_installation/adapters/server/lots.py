"""Joins the queue of lots (BC-010) to this installation: its folders, its projects, the INPE
e-mail of who asked and the graphics card (EPIC-113 Lote 3, ADR-081)."""

import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from functools import cached_property
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import UUID

from . import scenes_http
from .disks import FolderWindow, disks, same_computer
from .http import ServerDesk, graphics_card

LOTS = "dsgeorref.contexts.job_orchestration"
CATALOG = "dsgeorref.contexts.project_workspace"
WORKSPACE = f"{CATALOG}.adapters.catalog"
REGIONS = "dsgeorref_geo.contexts.reference_discovery.adapters.told_places"
COLLECTION = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.collection_map"
REPRODUCTION = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.reproduction_package"
PICTURES = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.photo_pictures"
ROOT = Path(__file__).resolve().parents[7]
TIMES = ROOT / "infra/server/tempos-0.1.0.json"
BESIDE = ROOT / "infra/mosaic-profiles/vizinhas-0.1.0.json"
CURRENT = ROOT / "infra/result-profiles/resultado-vigente-0.1.0.json"
BUDGET = ROOT / "infra/mosaic-profiles/orcamento-0.2.0.json"
CUDA = "import onnxruntime as o; print('CUDAExecutionProvider' in o.get_available_providers())"


def cuda() -> bool:
    """A card that the installed AI library can use; asked apart, not to load it here."""
    if graphics_card() is None:
        return False
    try:
        done = subprocess.run(  # nosec B603
            [sys.executable, "-c", CUDA], capture_output=True, text=True, timeout=120, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.stdout.strip() == "True"


def picture(photo: Path, out: Path, large: bool = False) -> Path | None:
    """The image libraries are loaded when the first photo is looked at, not with the server."""
    made: Path | None = import_module(PICTURES).picture(photo, out, large)
    return made


def drawn(path: Path, lots: Sequence[Mapping[str, Any]]) -> None:
    """The collection as a map file; its libraries are loaded when someone asks for it."""
    import_module(COLLECTION).write(path, lots)


def packed(folder: Path, title: str) -> Any:
    """What the photos of a lot were made from; found when someone asks for it (EPIC-049)."""
    return import_module(REPRODUCTION).items(folder, title)


def same_within() -> float:
    """Metres up to which two results of a photo are as good as each other (ADR-092)."""
    rule = import_module(f"{LOTS}.domain.lots.current")
    return float(rule.parse_profile(json.loads(CURRENT.read_text(encoding="utf-8"))))


def most_apart() -> float:
    """Metres from which a photo disagrees with the ones beside it, as the lots are made."""
    return float(json.loads(BESIDE.read_text(encoding="utf-8"))["max_mismatch_m"])


def needed(
    photos: Path, asked: list[str], output: Path, copied: int, spare: int = 0
) -> dict[str, Any] | None:
    """The same count the scripts make before they begin (`lote-cabe.ps1`, EPIC-103), and the
    copy of photos that are on another disk, which stays in the output's until the lot ends.
    `spare`: what the lot frees there by itself when it does not fit (ADR-093 D4)."""
    kept = {k: v for k, v in os.environ.items() if not k.upper().startswith("DSGEOREF_")}
    command = [sys.executable, "-m", "dsgeorref", "ops", "lot-preflight", str(photos),
               "--profile", str(BUDGET), *asked]  # fmt: skip
    try:
        done = subprocess.run(  # nosec B603
            command, cwd=ROOT, env={**kept, "PYTHONUTF8": "1"}, capture_output=True,
            encoding="utf-8", errors="replace", timeout=180, check=False,
        )  # fmt: skip
        report = json.loads(done.stdout)
        disks, memory = report["disks"], report["memory"]
        disk = output.stat().st_dev
        for d in disks:
            if (copied or spare) and os.stat(d["disk"]).st_dev == disk:
                d["peak_likely"] += copied
                d["free_bytes"] += spare
                d["missing_bytes"] = d["peak_likely"] + d["reserve_bytes"] - d["free_bytes"]
                d["verdict"] = "does_not_fit" if d["missing_bytes"] > 0 else "fits"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None  # the count is a help: the lot can still be made
    short = [d["missing_bytes"] for d in disks if d["verdict"] == "does_not_fit"]
    return {
        "fits": not short,
        "needed": sum(d["peak_likely"] for d in disks),
        "stays": sum(d["stays_likely"] for d in disks),
        "missing": max(short, default=0),
        "enough_memory": memory["verdict"] != "does_not_fit",
    }


class Installation:
    """What the queue asks of this server, always as it is now."""

    def __init__(self, desk: ServerDesk, composition: Any) -> None:
        self.desk, self.composition, self.window = desk, composition, FolderWindow()
        self.removal: Any = None  # the use case that deletes lots, made with the queue
        self.ports: Any = import_module(f"{LOTS}.application.lots.ports")
        self.errors: Any = import_module(f"{LOTS}.domain.lots.model")

    @cached_property
    def _gpu(self) -> bool:
        return cuda()

    def server(self) -> Any:
        return self.ports.Server(dict(self.desk.config.paths), self.desk.folder, self._gpu)

    def _workspace(self, ask: Callable[[Any], Any]) -> Any:
        refused: Any = import_module(f"{CATALOG}.domain.catalog.model").CatalogError
        try:
            return ask(self.composition.contexts[WORKSPACE].workspace)
        except refused as error:
            code = error.code if error.code == "authority_unavailable" else "folder_not_found"
            raise self.errors.LotError(code, "folderEntryId") from error

    def entry(self, credential: Any, address: str) -> str:
        def ask(workspace: Any) -> Any:
            return workspace.locate(credential, address)

        try:
            return str(self._workspace(ask))
        except self.errors.LotError:
            self.keep_roots()  # a disk that was plugged in after the server started
            return str(self._workspace(ask))

    def folder(self, credential: Any, entry: str) -> Path:
        return Path(self._workspace(lambda workspace: workspace.folder(credential, entry)))

    def keep_roots(self) -> None:
        """People look for photos in every disk of this computer; what is not in the disk of
        the output folder is copied to it (`adapters/lots/photos.py`)."""
        found = disks(Path(self.desk.config.paths["output"]))
        with self.composition.contexts[WORKSPACE].uow() as store:
            for root in found:
                store.keep_root(str(root), str(root))

    def choose(self, scope: dict[str, Any]) -> str | None:
        """The folder chosen in the window of the server's own computer. From any other, or
        when it cannot open, the screen shows its list, with the disks there are now."""
        try:
            if same_computer(scope):
                return self.window.choose(self.desk.config.language)
        except OSError:
            pass  # the list is for this too
        self.keep_roots()
        raise self.errors.LotError("dialog_unavailable")

    def leave(self, project: UUID, actor: UUID, files: bool) -> bool:
        """The lots of a project that is being deleted; the catalog speaks of it its own way."""
        catalog: Any = import_module(f"{CATALOG}.domain.catalog.model").CatalogError
        try:
            return bool(self.removal.project(project, actor, files))
        except self.errors.LotError as error:
            raise catalog(error.code) from error

    def region(self, text: str) -> dict[str, Any]:
        found = import_module(REGIONS).region_of(text)
        return {
            "label": found.label,
            "sheets": list(found.sheets),
            "others": list(found.others),
        }

    def space(self, photos: Path, gsd_m: float, copied: int) -> dict[str, Any] | None:
        paths = self.desk.config.paths
        new = Path(paths["output"]) / "lote-a-conferir"  # it only says the disk: never made
        asked = ["--search", new / "onde", "--analysis", paths["analysis"]]
        asked += ["--scenes", new / "cbers", "--cascade", new / "cascata", "--gsd-m", gsd_m]
        spare = scenes_http.idle_bytes(paths["output"])
        return needed(photos, [str(x) for x in asked], Path(paths["output"]), copied, spare)

    def names(self, projects: Sequence[UUID]) -> Mapping[UUID, str]:
        with self.composition.contexts[WORKSPACE].uow() as store:
            rows = [store.get("projects", {"id": project}) for project in projects]
        return {row["id"]: row["name"] for row in rows if row is not None}

    def inpe_email(self, account: UUID) -> str | None:
        with self.composition.tx.access.uow() as store:
            row = store.get("profiles", {"account_id": account})
        return row["inpe_email"] if row else None

    def person(self, account: UUID) -> str:
        """The name a decision is signed with."""
        with self.composition.tx.access.uow() as store:
            row = store.get("profiles", {"account_id": account})
            known = row or store.get("accounts", {"id": account}) or {}
        return str(known.get("display_name") or known["username"])


def kept(uow: Any, delivery: Any, places: Callable[..., Any]) -> Any:
    """What the finished lots delivered, copied to the database (EPIC-037, ADR-089). The ones there
    already are go apart: a disk that is off takes long to say that a folder is not there."""
    keeper = import_module(f"{LOTS}.application.lots.keeping").LotKeeper(uow, delivery, places)
    threading.Thread(target=keeper.every, name="guarda-de-lotes", daemon=True).start()
    return keeper


def collected(
    api: Any, web: Any, uow: Any, authorizer: Any, around: Installation, delivery: Any, keeper: Any
) -> None:
    """The history of the lots, its list, and where the folder of a moved one is (EPIC-037)."""
    application = f"{LOTS}.application.lots"
    past = import_module(f"{application}.collection").LotCollection(
        uow, authorizer, around.names, keeper
    )
    moves = import_module(f"{application}.moving").LotMoves(
        uow, authorizer, around, delivery, keeper
    )
    http = import_module(f"{LOTS}.adapters.lots.collection_http")
    http.register(api, past, moves, drawn, web)
    gathering = import_module(f"{application}.gathering").LotGathering(
        *(uow, authorizer, around.names, delivery, keeper),
        import_module(f"{LOTS}.adapters.lots.table").table,
        same_within(),
    )
    import_module(f"{LOTS}.adapters.lots.gathering_http").register(api, gathering, web)


def compared(
    api: Any, web: Any, uow: Any, authorizer: Any, around: Installation, keeper: Any
) -> Any:
    """The same photograph in the lots of a project, and which result counts (EPIC-070)."""
    photos = import_module(f"{LOTS}.application.lots.comparing").PhotoComparison(
        uow, authorizer, keeper, around.person, same_within()
    )
    import_module(f"{LOTS}.adapters.lots.comparing_http").register(api, photos, web)
    return photos


def register(api: Any, desk: ServerDesk, composition: Any, web: Any) -> Any:
    """The routes of the queue; returns its runner, for the server to start and stop."""
    adapters, application = f"{LOTS}.adapters", f"{LOTS}.application.lots"
    estimate: Any = import_module(f"{LOTS}.domain.lots.estimate")
    document = json.loads(TIMES.read_text(encoding="utf-8"))
    times = {gpu: estimate.reference(document, gpu) for gpu in (True, False)}
    uow = import_module(f"{adapters}.lots.postgres").PostgresLotUnitOfWork(
        composition.tx.access.uow.dsn
    )
    around = Installation(desk, composition)
    authorizer = import_module(f"{adapters}.http.identity").JobsAuthorizer(composition.tx)
    lots = import_module(f"{application}.service").Lots(uow, authorizer, around, times)
    checks = import_module(f"{application}.checking").LotChecks(uow, authorizer, around)
    import_module(f"{adapters}.lots.http").register(api, lots, checks, web)
    folder: Any = import_module(f"{adapters}.lots.folder_http")
    folder.register(api, authorizer, around.choose, web)
    output, backdrop = (import_module(f"{adapters}.lots.{x}") for x in ("output", "backdrop"))
    seen: Any = import_module(f"{adapters}.lots.searching").search
    images = backdrop.Backdrops()
    delivery: Any = import_module(f"{adapters}.lots.delivery")
    keeper = kept(uow, delivery, output.photos)
    maps = import_module(f"{application}.mapping").LotMaps(
        uow,
        authorizer,
        around.server,
        output.photos,
        output.area,
        images,
        backdrop.picture,
        lambda folder, region: seen(folder, import_module(REGIONS).grid(), region),
        keeper.ground,
    )
    import_module(f"{adapters}.lots.map_http").register(api, maps, web)
    reviews = import_module(f"{application}.reviewing").LotReviews(
        *(uow, authorizer, delivery),
        import_module(f"{adapters}.lots.reviewed").ReviewedFolders(done=keeper.lot),
        backdrop.OnePhoto(images),
        around.server,
        around.person,
        most_apart(),
    )
    import_module(f"{adapters}.lots.review_http").register(api, reviews, web)
    photos = compared(api, web, uow, authorizer, around, keeper)
    results = import_module(f"{application}.results").LotResults(
        *(uow, authorizer, delivery), around.names, picture, keeper, packed, photos.marks
    )
    import_module(f"{adapters}.lots.results_http").register(api, results, web)
    collected(api, web, uow, authorizer, around, delivery, keeper)
    disk: Any = import_module(f"{adapters}.lots.removing")
    around.removal = import_module(f"{application}.removal").Removal(
        uow, authorizer, disk.measure, disk.remove
    )
    import_module(f"{adapters}.lots.removal_http").register(api, around.removal, web)
    scenes_http.register(api, scenes_http.SceneDesk(desk, uow, around.names), web)
    composition.contexts[WORKSPACE].projects.leaving = around.leave
    around.keep_roots()
    desk.moved = around.keep_roots
    desk.closing = around.window.close
    launcher = import_module(f"{adapters}.lots.process").ScriptLauncher()
    return import_module(f"{application}.runner").Runner(uow, around, launcher, ended=keeper.lot)
