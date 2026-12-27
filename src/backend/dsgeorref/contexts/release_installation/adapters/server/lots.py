"""Joins the queue of lots (BC-010) to this installation: its folders, its projects, the INPE
e-mail of who asked and the graphics card (EPIC-113 Lote 3, ADR-081)."""

import json
import subprocess
import sys
from collections.abc import Mapping, Sequence
from functools import cached_property
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import UUID

from .http import ServerDesk, graphics_card

LOTS = "dsgeorref.contexts.job_orchestration"
CATALOG = "dsgeorref.contexts.project_workspace"
WORKSPACE = f"{CATALOG}.adapters.catalog"
TIMES = Path(__file__).resolve().parents[7] / "infra/server/tempos-0.1.0.json"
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

    def folder(self, credential: Any, entry: str) -> Path:
        refused: Any = import_module(f"{CATALOG}.domain.catalog.model").CatalogError
        try:
            found: Path = self.composition.contexts[WORKSPACE].workspace.folder(credential, entry)
        except refused as error:
            code = "folder_not_found" if error.public == "not_found" else "invalid_input"
            raise self.errors.LotError(code, "folderEntryId") from error
        return found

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
    import_module(f"{adapters}.lots.http").register(api, lots, web)
    launcher = import_module(f"{adapters}.lots.process").ScriptLauncher()
    return import_module(f"{application}.runner").Runner(uow, around, launcher)
