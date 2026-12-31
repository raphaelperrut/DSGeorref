"""Runs the lots of the queue, one at a time, in order of arrival (EPIC-113 Lote 3, ADR-081).

A thread of the server. A lot cut by the server being turned off goes back to its place and
starts again when the server does: the search and the downloads already done are kept by the
scripts, and the matching starts over in a new folder.
"""

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.lots.model import folder_name
from dsgeorref.contexts.job_orchestration.domain.lots.stages import Progress, failure

from .ports import Launcher, LotUnitOfWork, Record, Running, Surroundings

LOG = logging.getLogger(__name__)
TOLD_ERROR = "::erro "  # how infra/server/lote.ps1 says why a lot stopped


@dataclass
class Following:
    """What was heard from a running lot, and when it was last written down."""

    progress: Progress = field(default_factory=Progress)
    error: str = ""
    written: float = 0.0


class Runner:
    def __init__(
        self,
        uow: LotUnitOfWork,
        around: Surroundings,
        launcher: Launcher,
        *,
        pause_s: float = 2.0,
        write_every_s: float = 5.0,
        ended: Callable[[UUID], None] = lambda _lot: None,
    ) -> None:
        self.uow, self.around, self.launcher = uow, around, launcher
        self.pause_s, self.write_every_s = pause_s, write_every_s
        self.ended = ended  # what is done with a lot that reached its end
        self._off = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="fila-de-lotes", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """The running lot is stopped with everything it started, and waits for next time."""
        self._off.set()
        if self._thread is not None:
            self._thread.join(60)

    def _loop(self) -> None:
        recovered = False
        while not self._off.is_set():
            try:
                if not recovered:
                    self.recover()
                    recovered = True
                busy = self.run_next()
            except Exception:  # the queue outlives a database that was off for a moment
                LOG.exception("a fila de lotes tropeçou e tenta de novo")
                busy = False
            if not busy:
                self._off.wait(self.pause_s)

    def recover(self) -> None:
        """Whoever was running when the server fell: nothing of it stays, and it goes on."""
        with self.uow() as store:
            cut = [lot for lot in store.waiting() if lot["state"] == "running"]
        for lot in cut:
            self.launcher.clear(lot)
            self._back(lot)

    def _back(self, lot: Record) -> None:
        with self.uow() as store:
            now = store.get(lot["id"], lock=True)
            if now is None or now["state"] != "running":
                return
            # the last time it was heard of: the server may have been off since then
            stages = {"stages": _closed(now["stages"], now["updated_at"].isoformat())}
            if now["cancel_requested"]:
                ended = {"state": "cancelled", "finished_at": store.now()}
                store.update(now, {**ended, **stages})
            else:
                store.update(now, {"state": "queued", "process_id": None, **stages})

    def run_next(self) -> bool:
        with self.uow() as store:
            waiting = store.waiting()
            if not waiting or waiting[0]["state"] != "queued":
                return False
            lot = store.get(waiting[0]["id"], lock=True)
            if lot is None or lot["state"] != "queued":
                return True
            server, heard = self.around.server(), lot["updated_at"].isoformat()
            begun = {
                "state": "running",
                "started_at": store.now(),
                "process_id": None,
                "output_path": lot["output_path"] or str(self._output(server.paths["output"], lot)),
                "progress": {"gpu": server.gpu},
                "stages": [{**s, "again": True} for s in _closed(lot["stages"], heard)],
            }
            lot = store.update(lot, begun)
        try:
            email = self.around.inpe_email(lot["created_by"])
            if email is None:
                self._finish(lot, 1, "sem o e-mail do INPE", code="inpe_email_missing")
                return True
            photos = self.launcher.bring(lot, lambda: not self._stopping(lot))
            if photos is None:  # cancelled, or the server is being turned off
                self._stopped(lot)
                return True
            project = self.around.names([lot["project_id"]]).get(lot["project_id"], "")
            told = {
                "photos_path": str(photos),
                "photos_from": lot["photos_path"],
                "title": f"{project} {lot['name']}".strip(),
            }
            running = self.launcher.start({**lot, **told}, server, email)
        except Exception as error:
            LOG.exception("o lote não começou")
            self._finish(lot, 1, str(error) or type(error).__name__)
            return True
        self._follow(lot, running)
        return True

    def _stopping(self, lot: Record) -> bool:
        with self.uow() as store:
            row = store.get(lot["id"])
        return self._off.is_set() or row is None or bool(row["cancel_requested"])

    def _stopped(self, lot: Record) -> None:
        if self._off.is_set():
            self._back(lot)
        else:
            self._finish(lot, 1, "", cancelled=True)

    def _output(self, output: str, lot: Record) -> Path:
        """`output/project/lot`; the project's name can repeat, its number does not."""
        names = self.around.names([lot["project_id"]])
        project = folder_name(names.get(lot["project_id"], "projeto"))
        parent = Path(output) / f"{project}-{lot['project_id'].hex[-6:]}"
        wanted, k = folder_name(lot["name"]), 1
        while (parent / (name := wanted if k == 1 else f"{wanted}-{k}")).exists():
            k += 1
        return parent / name

    def _follow(self, lot: Record, running: Running) -> None:
        with self.uow() as store:
            current = store.get(lot["id"], lock=True)
            if current is not None:
                store.update(current, {"process_id": running.pid})
        said: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=_hear, args=(running, said), daemon=True).start()
        heard, closed, cancelled = Following(), False, False
        while not closed:
            try:
                line = said.get(timeout=1.0)
                closed = line is None
                if line is not None:
                    self._note(lot, heard, line)
            except queue.Empty:
                pass
            if self._off.is_set() or self._write(lot, heard):
                cancelled = not self._off.is_set()
                running.stop()
                break
        code = _wait(running)
        self._write(lot, heard, force=True)
        # cut in the middle, whatever the code says; one that had already ended is ended
        if self._off.is_set() and (not closed or code != 0):
            self._back(lot)
        else:
            self._finish(lot, code, heard.error, cancelled=cancelled)

    def _note(self, lot: Record, heard: Following, line: str) -> None:
        if line.startswith(TOLD_ERROR):
            heard.error = line[len(TOLD_ERROR) :]
            return
        after = heard.progress.after(line)
        if any(
            getattr(after, k) != getattr(heard.progress, k) for k in ("stage", "round", "doing")
        ):
            heard.written = 0.0  # a new stage is seen at once
        heard.progress = after

    def _write(self, lot: Record, heard: Following, *, force: bool = False) -> bool:
        """Keeps the row up to date; True when someone asked to cancel."""
        if not force and time.monotonic() - heard.written < self.write_every_s:
            return False
        heard.written = time.monotonic()
        with self.uow() as store:
            row = store.get(lot["id"], lock=True)
            if row is None or row["state"] != "running":
                return True
            told = {
                k: v for k, v in asdict(heard.progress).items() if v is not None and k != "counting"
            }
            progress = {**told, "gpu": row["progress"].get("gpu", False)}
            positioned, delivered = self.launcher.counts(Path(row["output_path"]))
            changes = {
                "progress": progress,
                "stages": _stages(row["stages"], heard.progress.stage, store.now().isoformat()),
                "positioned": positioned,
                "delivered": delivered,
            }
            if any(row[name] != value for name, value in changes.items()):
                store.update(row, changes)
            return bool(row["cancel_requested"])

    def _finish(
        self, lot: Record, exit_code: int, told: str, *, cancelled: bool = False, code: str = ""
    ) -> None:
        with self.uow() as store:
            row = store.get(lot["id"], lock=True)
            if row is None or row["state"] != "running":
                return
            now = store.now()
            stages = _closed(row["stages"], now.isoformat())
            ending: dict[str, Any] = {"finished_at": now, "process_id": None, "stages": stages}
            if cancelled or (exit_code != 0 and row["cancel_requested"]):
                ending |= {"state": "cancelled"}
            elif exit_code == 0:
                ending |= {"state": "succeeded"}
            else:
                known, text = failure(told)
                ending |= {"state": "failed", "failure_code": code or known, "failure_text": text}
            store.update(row, ending)
        self._drop(lot)
        if ending["state"] == "succeeded":
            try:
                self.ended(lot["id"])
            except Exception:  # what it does can be done again; the lot has ended
                LOG.exception("o resultado do lote não foi guardado")

    def _drop(self, lot: Record) -> None:
        try:
            self.launcher.drop(lot)
        except OSError:
            LOG.exception("a cópia das fotos não foi apagada")


def _hear(running: Running, said: "queue.Queue[str | None]") -> None:
    try:
        for line in running.lines():
            said.put(line)
    finally:
        said.put(None)


def _wait(running: Running, seconds: float = 30.0) -> int:
    deadline = time.monotonic() + seconds
    while (code := running.poll()) is None:
        if time.monotonic() > deadline:
            running.stop()
            deadline = time.monotonic() + seconds
        time.sleep(0.1)
    return code


def _closed(stages: list[Record], at: str) -> list[Record]:
    return [s if s.get("finishedAt") else {**s, "finishedAt": at} for s in stages]


def _stages(stages: list[Record], stage: str | None, at: str) -> list[Record]:
    """The stages gone through, with the times. One started again takes the place it had, and
    keeps the time it had already taken."""
    if stage is None or (
        stages and stages[-1]["stage"] == stage and not stages[-1].get("finishedAt")
    ):
        return stages
    before = [s for s in stages if s["stage"] != stage]
    start = datetime.fromisoformat(at)
    for past in _closed([s for s in stages if s["stage"] == stage], at):
        ended, began = (datetime.fromisoformat(past[k]) for k in ("finishedAt", "startedAt"))
        start -= ended - began
    again = {"again": True} if len(before) < len(stages) else {}
    return [*_closed(before, at), {"stage": stage, "startedAt": start.isoformat(), **again}]
