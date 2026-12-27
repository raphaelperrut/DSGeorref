"""Starts a lot as `infra/server/lote.ps1` and stops it with everything it started (ADR-081).

The script keeps `em-uso` open while it runs. After a hard stop of the server that file says
whether something is still working in the lot's folder; only then the old process is ended.
"""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import time
from collections.abc import Iterator, Mapping
from importlib import import_module
from pathlib import Path
from typing import Any

from dsgeorref.contexts.job_orchestration.application.lots.ports import Record, Server
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

ROOT = Path(__file__).resolve().parents[7]
SCRIPT = ROOT / "infra/server/lote.ps1"
IN_USE, REQUEST, LOG = "em-uso", "pedido.json", "registro.txt"
WINDOWS = os.name == "nt"


def shell() -> str:
    """PowerShell 7 when there is one; every Windows has the other."""
    found = shutil.which("pwsh") or shutil.which("powershell")
    if found is None:
        raise FileNotFoundError("PowerShell não encontrado")
    return found


def stop_tree(pid: int) -> None:
    """The process and what it started: the PowerShell, the Python of each step."""
    if WINDOWS:
        command = shutil.which("taskkill") or "taskkill"
        subprocess.run(  # nosec B603
            [command, "/PID", str(pid), "/T", "/F"], capture_output=True, check=False
        )
        return
    with contextlib.suppress(ProcessLookupError):
        # all at once: a step that ended first would look finished to the script
        os.killpg(pid, signal.SIGKILL)


class LotProcess:
    def __init__(self, process: "subprocess.Popen[str]", log: Path) -> None:
        self.process, self.log, self.pid = process, log, process.pid

    def lines(self) -> Iterator[str]:
        """What the scripts say, also kept in the lot's folder for who needs to look."""
        if self.process.stdout is None:
            return
        with self.log.open("a", encoding="utf-8") as kept, self.process.stdout as said:
            for line in said:
                kept.write(line)
                kept.flush()
                yield line.rstrip("\r\n")

    def poll(self) -> int | None:
        return self.process.poll()

    def stop(self) -> None:
        stop_tree(self.pid)


def held(path: Path) -> bool:
    """Whether the script of the lot still has its file open."""
    try:
        with path.open("r+b") as handle:
            if WINDOWS:
                return False  # the script opens it without sharing: opening it is the proof
            fcntl: Any = import_module("fcntl")
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            return False
    except FileNotFoundError:
        return False
    except PermissionError:
        return True


class ScriptLauncher:
    def __init__(self, script: Path = SCRIPT) -> None:
        self.script = script

    def start(self, lot: Record, server: Server, email: str) -> LotProcess:
        output = Path(lot["output_path"])
        output.mkdir(parents=True, exist_ok=True)
        if held(output / IN_USE):
            raise LotError("duplicate")
        request = output / REQUEST
        document = json.dumps(request_of(lot, server), ensure_ascii=False, indent=1)
        request.write_text(document, encoding="utf-8")
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        process = subprocess.Popen(  # nosec B603
            [shell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.script),
             "-Pedido", str(request)],
            cwd=ROOT, env=environment(os.environ, email), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
            errors="replace", start_new_session=not WINDOWS, creationflags=flags,
        )  # fmt: skip
        return LotProcess(process, output / LOG)

    def clear(self, lot: Record) -> None:
        if not lot["output_path"] or not lot["process_id"]:
            return
        in_use = Path(lot["output_path"]) / IN_USE
        if held(in_use):
            stop_tree(lot["process_id"])
            for _ in range(50):
                if not held(in_use):
                    return
                time.sleep(0.2)
            raise LotError("authority_unavailable")

    def counts(self, output: Path) -> tuple[int | None, int | None]:
        return positioned(output), delivered(output)


def environment(given: Mapping[str, str], email: str) -> dict[str, str]:
    """Nothing of the server's own secrets goes to the scripts; the INPE e-mail goes only
    here, never to a file nor to the command line."""
    kept = {k: v for k, v in given.items() if not k.upper().startswith("DSGEOREF_")}
    return {**kept, "DSGEOREF_INPE_EMAIL": email, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}


def request_of(lot: Record, server: Server) -> dict[str, Any]:
    projects = server.folder / "projetos"
    return {
        "Fotos": lot["photos_path"],
        "GsdFoto": lot["gsd_m"],
        "Decada": lot["decade"],
        "Brasil": server.paths["mosaic"],
        "Analise": server.paths["analysis"],
        "Pack": server.paths["sparse_model"],
        "PackLoftr": server.paths["semidense_model"],
        "Terreno": server.paths["terrain"],
        "TipoFoto": lot["photo_type"],
        "Projetos": str(projects),
        "Saida": lot["output_path"],
        "Lote": f"lote-{lot['id'].hex[-12:]}",
        "Cuda": server.gpu,
        "Regiao": lot["region_sheets"],
        "SeguirMesmoAssim": lot["proceed"],
    }


def positioned(output: Path) -> int | None:
    """How many photos the search placed; None before it ends."""
    try:
        document = json.loads((output / "onde/posicoes.json").read_text(encoding="utf-8-sig"))
        return len(document["photos"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def delivered(output: Path) -> int | None:
    """Photos with a file in the newest cascade, the one that counts."""
    folders = [p for p in output.glob("cascata*") if (p / "entrega/final").is_dir()]
    if not folders:
        return None
    newest = max(folders, key=lambda p: p.stat().st_ctime)
    return sum(1 for _ in (newest / "entrega/final").glob("*_georref.render.json"))
