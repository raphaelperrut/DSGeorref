"""Process trees from /proc (EPIC-067 Lote 2). Works on Linux only; loads anywhere.

A process is identified by (pid, starttime): a pid alone may be reused by an unrelated
process once the original dies, so nothing is signalled unless its starttime still
matches what was seen.
"""

import contextlib
import ctypes
import os
from collections.abc import Iterable
from pathlib import Path

PROC = Path("/proc")
# The installed server loads this module on Windows, where nothing is supervised through it.
PAGE = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
PR_SET_CHILD_SUBREAPER = 36
Process = tuple[int, int]  # (pid, starttime)


def _stat(pid: int) -> list[str] | None:
    """Fields after the command name: state, ppid, pgrp, session, ..., starttime (19)."""
    try:
        text = (PROC / str(pid) / "stat").read_text()
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None
    fields = text.rsplit(")", 1)[1].split()
    return None if fields[0] in ("Z", "X") else fields  # a zombie no longer runs


def identity(pid: int) -> Process | None:
    fields = _stat(pid)
    return None if fields is None else (pid, int(fields[19]))


def alive(process: Process) -> bool:
    return identity(process[0]) == process


def tree(root: Process) -> set[Process]:
    """The root and every live descendant, through the parent links in /proc."""
    if not alive(root):
        return set()
    children: dict[int, list[Process]] = {}
    for entry in PROC.iterdir():
        if entry.name.isdigit() and (fields := _stat(int(entry.name))) is not None:
            children.setdefault(int(fields[1]), []).append((int(entry.name), int(fields[19])))
    found, pending = {root}, [root[0]]
    while pending:
        for child in children.get(pending.pop(), ()):
            if child not in found:
                found.add(child)
                pending.append(child[0])
    return found


def resident_bytes(processes: Iterable[Process]) -> int:
    total = 0
    for pid, _start in processes:
        try:
            total += int((PROC / str(pid) / "statm").read_text().split()[1]) * PAGE
        except (FileNotFoundError, ProcessLookupError, PermissionError, IndexError):
            continue  # gone meanwhile
    return total


def signal_all(processes: Iterable[Process], number: int) -> None:
    for process in processes:
        if alive(process):
            with contextlib.suppress(ProcessLookupError):
                os.kill(process[0], number)


def become_subreaper() -> None:
    """Descendants orphaned below this process are reparented to it, not to init, so a
    grandchild that leaves the process group (setsid) stays in the tree."""
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_CHILD_SUBREAPER)")
