"""The output folder of a lot follows what people decided (EPIC-035, ADR-086).

`revisao.json` is written in the lot's folder, and `lote-exportar.ps1`, which makes the output
folder of every lot, makes it again with it: it changes whole, only when the new one is ready.
One at a time, a moment after the last decision, so that a person who goes through ten photos
does not have it made ten times.
"""

import json
import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.application.lots.ports import Record

from .delivery import FOLDER
from .output import _document
from .process import ROOT, environment, shell

LOG = logging.getLogger(__name__)
REVIEW, VERSION = "revisao.json", "1.0.0"
MISSING = "posicoes-que-faltam.json"
QUIET_S, LIMIT_S, AGAIN_S = 5.0, 1800, 60.0
LOW = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
Row = tuple[Path, float]


def cascade(output: Path) -> Path | None:
    """The one that ended last: the output folder is of it. One that ran only for the photos
    that were missing has a folder of its own (`lote-saida.ps1`)."""
    ended = [p.parent for p in output.glob("cascata*/completar.json")
             if not str((_document(p) or {}).get("Posicoes")).endswith(MISSING)]  # fmt: skip
    return max(ended, key=lambda p: (p / "completar.json").stat().st_mtime, default=None)


def export(output: Path) -> bool:
    """Runs the script of the lots; what it says goes to the log of the lot's folder."""
    found = cascade(output)
    if found is None:
        return False
    command = [shell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
               str(ROOT / "infra/lots/lote-exportar.ps1"), "-Cascata", str(found),
               "-Automatica"]  # fmt: skip
    try:
        done = subprocess.run(  # nosec B603
            command, cwd=ROOT, env=environment(os.environ, ""), stdin=subprocess.DEVNULL,
            capture_output=True, timeout=LIMIT_S, check=False, creationflags=LOW,
        )  # fmt: skip
        with (output / "registro.txt").open("ab") as log:
            log.write(done.stdout + done.stderr)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def applied(output: Path) -> int | None:
    """The number of the last decision that is in the output folder."""
    found = _document(output / FOLDER / REVIEW)
    return int(found["last"]) if isinstance(found, dict) and "last" in found else None


def _write(path: Path, document: Mapping[str, Any]) -> None:
    part = path.with_name(f"{path.name}.parte")
    part.write_text(json.dumps(document, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(part, path)


class ReviewedFolders:
    def __init__(
        self,
        make: Callable[[Path], bool] = export,
        quiet_s: float = QUIET_S,
        done: Callable[[UUID], None] = lambda _lot: None,
    ) -> None:
        self.make, self.quiet_s, self.done = make, quiet_s, done
        self._lock, self._one = threading.Lock(), threading.Lock()
        self._asked: dict[UUID, float] = {}  # when each was last asked for, while it is made
        self._failed: dict[UUID, tuple[int | None, float]] = {}

    def state(self, lot: Record, last: int | None) -> str:
        output = Path(lot["output_path"])
        with self._lock:
            going = lot["id"] in self._asked
            number, when = self._failed.get(lot["id"], (None, 0.0))
        if last is None or applied(output) == last:
            return "updating" if going else "ready"
        if going:
            return "updating"
        if number == last and time.monotonic() - when < AGAIN_S:
            return "outdated"
        # the server was turned off before it, or a file of it was open: once more
        self._ask(lot, last)
        return "outdated" if number == last else "updating"

    def follow(self, lot: Record, decisions: Mapping[str, Record]) -> None:
        last = max(d["number"] for d in decisions.values())
        photos = {
            name: {"decision": d["decision"], "by": d["reviewer"], "at": d["at"].isoformat()}
            for name, d in sorted(decisions.items())
        }
        document = {"schema_version": VERSION, "last": last, "photos": photos}
        _write(Path(lot["output_path"]) / REVIEW, document)
        self._ask(lot, last)

    def _ask(self, lot: Record, last: int) -> None:
        with self._lock:
            going = lot["id"] in self._asked
            self._asked[lot["id"]] = time.monotonic()
        if not going:
            args = (lot["id"], Path(lot["output_path"]))
            threading.Thread(target=self._follow, args=args, daemon=True).start()

    def _follow(self, lot_id: UUID, output: Path) -> None:
        while True:
            with self._lock:
                asked = self._asked[lot_id]
            wait = asked + self.quiet_s - time.monotonic()
            if wait > 0:
                time.sleep(wait)
                continue
            wanted = _document(output / REVIEW)
            number = int(wanted["last"]) if isinstance(wanted, dict) else None
            with self._one:
                made = self.make(output) and applied(output) == number
            with self._lock:
                if self._asked[lot_id] != asked:  # another decision, meanwhile
                    continue
                del self._asked[lot_id]
                self._failed.pop(lot_id, None)
                if not made:
                    LOG.warning("a pasta de saída não acompanhou a revisão")
                    self._failed[lot_id] = number, time.monotonic()
            try:
                self.done(lot_id)
            except Exception:  # the next look at the lot does the same
                LOG.exception("o resultado do lote não foi guardado")
            return
