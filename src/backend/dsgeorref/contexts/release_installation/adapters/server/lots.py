"""Joins the queue of lots (BC-010) to this installation: its folders, its projects, the INPE
e-mail of who asked and the graphics card (EPIC-113 Lote 3, ADR-081)."""

import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from functools import cached_property
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import UUID

from .http import ServerDesk, graphics_card

LOTS = "dsgeorref.contexts.job_orchestration"
CATALOG = "dsgeorref.contexts.project_workspace"
WORKSPACE = f"{CATALOG}.adapters.catalog"
REGIONS = "dsgeorref_geo.contexts.reference_discovery.adapters.told_places"
ROOT = Path(__file__).resolve().parents[7]
TIMES = ROOT / "infra/server/tempos-0.1.0.json"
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


def disk_of(folder: Path) -> Path:
    """`E:\\` in Windows. Elsewhere, where its disk is mounted; the whole system is never given."""
    if folder.drive:
        return Path(folder.anchor)
    here = folder
    while here.parent != here and here.parent.stat().st_dev == here.stat().st_dev:
        here = here.parent
    return folder.parent if here.parent == here else here


def needed(photos: Path, asked: list[str]) -> dict[str, Any] | None:
    """The same count the scripts make before they begin (`lote-cabe.ps1`, EPIC-103)."""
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
        self.desk, self.composition = desk, composition
        self.ports: Any = import_module(f"{LOTS}.application.lots.ports")
        self.errors: Any = import_module(f"{LOTS}.domain.lots.model")

    @cached_property
    def _gpu(self) -> bool:
        return cuda()

    def server(self) -> Any:
        return self.ports.Server(dict(self.desk.config.paths), self.desk.folder, self._gpu)

    def _workspace(self, ask: Callable[[Any], Any]) -> Any:
        refused: Any = import_module(f"{CATALOG}.domain.catalog.model").CatalogError
        codes = {"root_not_found": "other_disk", "authority_unavailable": "authority_unavailable"}
        try:
            return ask(self.composition.contexts[WORKSPACE].workspace)
        except refused as error:
            code = codes.get(error.code, "folder_not_found")
            raise self.errors.LotError(code, "folderEntryId") from error

    def entry(self, credential: Any, address: str) -> str:
        return str(self._workspace(lambda workspace: workspace.locate(credential, address)))

    def folder(self, credential: Any, entry: str) -> Path:
        return Path(self._workspace(lambda workspace: workspace.folder(credential, entry)))

    def keep_root(self) -> None:
        """People look for photos in the disk of the output folder, the only one that serves."""
        root = disk_of(Path(self.desk.config.paths["output"]))
        with self.composition.contexts[WORKSPACE].uow() as store:
            store.keep_root(str(root), str(root))

    def region(self, text: str) -> dict[str, Any]:
        found = import_module(REGIONS).region_of(text)
        return {
            "label": found.label,
            "sheets": list(found.sheets),
            "others": list(found.others),
        }

    def space(self, photos: Path, gsd_m: float) -> dict[str, Any] | None:
        paths = self.desk.config.paths
        new = Path(paths["output"]) / "lote-a-conferir"  # it only says the disk: never made
        asked = ["--search", new / "onde", "--analysis", paths["analysis"]]
        asked += ["--scenes", new / "cbers", "--cascade", new / "cascata", "--gsd-m", gsd_m]
        return needed(photos, [str(x) for x in asked])

    def names(self, projects: Sequence[UUID]) -> Mapping[UUID, str]:
        with self.composition.contexts[WORKSPACE].uow() as store:
            rows = [store.get("projects", {"id": project}) for project in projects]
        return {row["id"]: row["name"] for row in rows if row is not None}

    def inpe_email(self, account: UUID) -> str | None:
        with self.composition.tx.access.uow() as store:
            row = store.get("profiles", {"account_id": account})
        return row["inpe_email"] if row else None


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
    around.keep_root()
    desk.moved = around.keep_root
    launcher = import_module(f"{adapters}.lots.process").ScriptLauncher()
    return import_module(f"{application}.runner").Runner(uow, around, launcher)
