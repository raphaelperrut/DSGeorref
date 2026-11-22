"""Hardware fixtures: snapshots and a stand-in for nvidia-smi."""

import shlex
import sys
from datetime import UTC, datetime
from pathlib import Path

from dsgeorref.contexts.operations_audit.domain.hardware.model import GpuDevice, Snapshot

GIB = 1 << 30


def snapshot(cores=8, memory=16 * GIB, disk_free=50 * GIB, gpu_state="absent", gpus=()):
    return Snapshot(
        datetime(2026, 11, 22, tzinfo=UTC),
        cores,
        "x86_64",
        "Synthetic CPU",
        memory,
        memory // 2,
        {"workspace_objects": (100 * GIB, disk_free)},
        gpu_state,
        tuple(gpus),
    )


def gpu(index=0, vram=8 * GIB, name="Synthetic GPU"):
    return GpuDevice(index, name, vram, vram // 2, "550.54")


def nvidia_smi(tmp_path: Path, stdout: str = "", code: int = 0, sleep: float = 0.0) -> list[str]:
    """A fake tool that prints `stdout` and exits with `code` (argv is ignored)."""
    script = tmp_path / f"nvidia-smi-{abs(hash((stdout, code, sleep)))}.py"
    script.write_text(
        "import sys, time\n"
        f"time.sleep({sleep!r})\n"
        f"sys.stdout.write({stdout!r})\n"
        f"sys.exit({code})\n",
        encoding="utf-8",
    )
    return [sys.executable, "-I", str(script)]


def command_line(argv: list[str]) -> str:
    return shlex.join(argv)
