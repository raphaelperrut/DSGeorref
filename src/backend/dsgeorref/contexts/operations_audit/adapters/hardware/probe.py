"""Host hardware probe (STORY-0512): CPU, memory, disk and NVIDIA GPUs.

No accelerator library is imported (REQ-HW-001). The GPU is read through
`nvidia-smi`, treated as untrusted input: bounded time and output, strict parsing.
A missing tool means no GPU; a tool that fails or prints anything unexpected
means the probe failed, which is never confused with "no GPU".
"""

import os
import platform
import selectors
import shutil
import subprocess
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from dsgeorref.contexts.operations_audit.domain.hardware.model import GpuDevice, Snapshot

GPU_QUERY = (
    "--query-gpu=index,name,memory.total,memory.free,driver_version",
    "--format=csv,noheader,nounits",
)
MAX_OUTPUT = 64 * 1024
MAX_DEVICES = 64
MAX_MIB = 1 << 24  # 16 TiB per device: anything above is not a real reading
MIB = 1 << 20


class ProbeFailed(Exception):
    """The GPU tool answered, but not with a reading we can trust."""


def _text(value: str, limit: int = 128) -> str:
    value = value.strip()
    if not value or len(value) > limit or not value.isprintable():
        raise ProbeFailed("unexpected text")
    return value


def _mib(value: str) -> int:
    value = value.strip()
    if not value.isdigit() or int(value) > MAX_MIB:
        raise ProbeFailed("unexpected quantity")
    return int(value) * MIB


def parse_gpus(output: bytes) -> tuple[GpuDevice, ...]:
    if len(output) > MAX_OUTPUT:
        raise ProbeFailed("output too large")
    try:
        lines = [line for line in output.decode("utf-8").splitlines() if line.strip()]
    except UnicodeDecodeError as error:
        raise ProbeFailed("not text") from error
    if not lines or len(lines) > MAX_DEVICES:
        raise ProbeFailed("unexpected device count")
    devices = []
    for line in lines:
        fields = line.split(",")
        if len(fields) != 5:
            raise ProbeFailed("unexpected columns")
        index, name, total, free, driver = fields
        if not index.strip().isdigit():
            raise ProbeFailed("unexpected index")
        device = GpuDevice(int(index), _text(name), _mib(total), _mib(free), _text(driver, 32))
        if device.memory_free_bytes > device.memory_total_bytes:
            raise ProbeFailed("free above total")
        devices.append(device)
    if len({device.index for device in devices}) != len(devices):
        raise ProbeFailed("duplicate index")
    return tuple(sorted(devices, key=lambda device: device.index))


class HostProbe:
    def __init__(
        self,
        directories: Mapping[str, str],
        gpu_command: Sequence[str] = ("nvidia-smi",),
        timeout: float = 10.0,
        meminfo: Path = Path("/proc/meminfo"),
        cpuinfo: Path = Path("/proc/cpuinfo"),
    ) -> None:
        self.directories, self.gpu_command, self.timeout = (
            dict(directories),
            tuple(gpu_command),
            timeout,
        )
        self.meminfo, self.cpuinfo = meminfo, cpuinfo

    def capture(self) -> Snapshot:
        total, available = self._memory()
        state, gpus = self._gpus()
        return Snapshot(
            datetime.now(UTC),
            self._cores(),
            platform.machine() or "unknown",
            self._cpu_model(),
            total,
            available,
            self._disks(),
            state,
            gpus,
        )

    @staticmethod
    def _cores() -> int:
        # The affinity mask reflects container and taskset limits; cpu_count does not.
        affinity = getattr(os, "sched_getaffinity", None)
        return len(affinity(0)) if affinity else (os.cpu_count() or 1)

    def _cpu_model(self) -> str:
        try:
            for line in self.cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
                key, _, value = line.partition(":")
                if key.strip() == "model name":
                    return _text(value)
        except (OSError, ProbeFailed):
            pass
        return platform.processor()[:128] or "unknown"

    def _memory(self) -> tuple[int, int]:
        try:
            fields = {}
            for line in self.meminfo.read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition(":")
                number, _, unit = value.strip().partition(" ")
                if number.isdigit() and unit == "kB":
                    fields[key] = int(number) * 1024
            return fields["MemTotal"], fields.get("MemAvailable", fields.get("MemFree", 0))
        except (OSError, KeyError):
            page = os.sysconf("SC_PAGE_SIZE")
            return page * os.sysconf("SC_PHYS_PAGES"), page * os.sysconf("SC_AVPHYS_PAGES")

    def _disks(self) -> dict[str, tuple[int, int]]:
        found = {}
        for label, directory in self.directories.items():
            try:
                usage = shutil.disk_usage(directory)
            except OSError:
                continue  # an unavailable directory is reported as such by eligibility
            found[label] = (usage.total, usage.free)
        return found

    def _gpus(self) -> tuple[str, tuple[GpuDevice, ...]]:
        if not self.gpu_command or shutil.which(self.gpu_command[0]) is None:
            return "absent", ()
        try:
            return "present", parse_gpus(self._run([*self.gpu_command, *GPU_QUERY]))
        except (OSError, subprocess.SubprocessError, ProbeFailed):
            return "probe_failed", ()

    def _run(self, argv: list[str]) -> bytes:
        """Read at most MAX_OUTPUT bytes before the deadline; the tool dies otherwise."""
        deadline = time.monotonic() + self.timeout
        chunks, size = [], 0
        process = subprocess.Popen(  # nosec B603
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
        try:
            pipe = process.stdout
            if pipe is None:
                raise ProbeFailed("no output pipe")
            with selectors.DefaultSelector() as selector:
                selector.register(pipe, selectors.EVENT_READ)
                while True:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise ProbeFailed("timeout")
                    if not selector.select(left):
                        continue
                    chunk = os.read(pipe.fileno(), 65536)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_OUTPUT:
                        raise ProbeFailed("output too large")
                    chunks.append(chunk)
            if process.wait(timeout=max(deadline - time.monotonic(), 0.01)) != 0:
                raise ProbeFailed("tool failed")
            return b"".join(chunks)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            if process.stdout is not None:
                process.stdout.close()
