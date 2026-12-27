"""The disks of this computer, and its own window to choose a folder (EPIC-032, ADR-083).

The window opens on the screen of the server, so only who is sitting at it may ask: the request
comes from the very address it arrives at. It runs apart, in a small process of its own.
"""

import os
import string
import subprocess
import sys
import threading
from importlib import import_module
from pathlib import Path
from typing import Any

WINDOWS = os.name == "nt"
KINDS = (2, 3, 4)  # GetDriveType: removable, fixed, of the network with a letter
WAIT_S = 300
TITLE = {"pt-BR": "Pasta das fotos", "en": "Folder of the photos"}
WINDOW = """
import sys, tkinter
from tkinter import filedialog
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
root.update()
root.focus_force()
chosen = filedialog.askdirectory(parent=root, title=sys.argv[1], mustexist=True)
sys.stdout.buffer.write(chosen.encode("utf-8"))
"""


def disk_of(folder: Path) -> Path:
    """`E:\\` in Windows. Elsewhere, where its disk is mounted; the whole system is never given."""
    if folder.drive:
        return Path(folder.anchor)
    here = folder
    while here.parent != here and here.parent.stat().st_dev == here.stat().st_dev:
        here = here.parent
    return folder.parent if here.parent == here else here


def disks(output: Path) -> list[Path]:
    """Where people may look for photos: in Windows, every disk that answers now."""
    first = disk_of(output)
    if not WINDOWS:
        return [first]
    kind: Any = import_module("ctypes").windll.kernel32.GetDriveTypeW
    letters = [Path(f"{letter}:\\") for letter in string.ascii_uppercase]
    others = [d for d in letters if d != first and kind(str(d)) in KINDS and os.path.isdir(d)]
    return [first, *others]


class FolderWindow:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: subprocess.Popen[bytes] | None = None

    def choose(self, language: str) -> str | None:
        """What the person chose, or None when they closed it; OSError when it cannot open."""
        if not WINDOWS or not self._lock.acquire(blocking=False):
            raise OSError("no window here, or one is already open")
        try:
            title = TITLE.get(language, TITLE["en"])
            self._open = subprocess.Popen(  # nosec B603
                [sys.executable, "-c", WINDOW, title], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )  # fmt: skip
            try:
                said, _ = self._open.communicate(timeout=WAIT_S)
            except subprocess.TimeoutExpired:
                self._open.kill()
                self._open.communicate()
                return None
            if self._open.returncode != 0:
                raise OSError("the window did not open")
            chosen = said.decode("utf-8").strip()
            return str(Path(chosen)) if chosen else None
        finally:
            self._open = None
            self._lock.release()

    def close(self) -> None:
        """The server is being turned off: nobody waits for the answer any more."""
        opened = self._open
        if opened is not None:
            opened.kill()


def same_computer(scope: dict[str, Any]) -> bool:
    """Whether who asks is at the server: both ends of the connection have one address."""
    client, server = scope.get("client"), scope.get("server")
    return bool(client and server and client[0] == server[0])
