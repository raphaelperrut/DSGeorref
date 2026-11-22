"""STORY-0512: the host probe reads real limits and treats nvidia-smi as untrusted."""

import pytest
from dsgeorref.contexts.operations_audit.adapters.hardware.probe import (
    HostProbe,
    ProbeFailed,
    parse_gpus,
)
from fakes import GIB, nvidia_smi

GOOD = "0, NVIDIA RTX A4000, 16376, 15000, 550.54.14\n1, NVIDIA RTX A4000, 16376, 100, 550.54.14\n"


def test_reads_this_host(tmp_path):
    probe = HostProbe({"workspace_objects": str(tmp_path)}, gpu_command=("absent-nvidia-smi",))
    host = probe.capture()
    assert host.logical_cores >= 1 and host.memory_total_bytes > 0
    assert host.disks["workspace_objects"][1] > 0
    assert (host.gpu_state, host.gpus) == ("absent", ())
    assert host.document()["gpu"] is None


def test_parses_devices(tmp_path):
    probe = HostProbe({}, gpu_command=nvidia_smi(tmp_path, GOOD))
    host = probe.capture()
    assert host.gpu_state == "present"
    assert [(d.index, d.memory_total_bytes) for d in host.gpus] == [
        (0, 16376 << 20),
        (1, 16376 << 20),
    ]
    assert host.document()["gpu"]["devices"][1]["memoryFreeBytes"] == 100 << 20


@pytest.mark.parametrize(
    ("stdout", "code", "sleep"),
    (
        ("", 9, 0),  # "No devices were found" / driver not loaded
        (GOOD, 0, 5),  # hangs past the timeout
        ("", 0, 0),
        ("0, GPU, 100, 50\n", 0, 0),
        ("0, GPU, 100, 50, 550, extra\n", 0, 0),
        ("0, GPU, -1, 50, 550\n", 0, 0),
        ("0, GPU, 100, 200, 550\n", 0, 0),
        ("0, GPU, 99999999999, 50, 550\n", 0, 0),
        ("0, GPU\x1b[31m, 100, 50, 550\n", 0, 0),
        ("0, GPU, 100, 50, 550\n0, GPU, 100, 50, 550\n", 0, 0),
        ("x" * (70 * 1024), 0, 0),
    ),
)
def test_untrusted_gpu_output_is_a_failed_probe(tmp_path, stdout, code, sleep):
    probe = HostProbe({}, gpu_command=nvidia_smi(tmp_path, stdout, code, sleep))
    probe.timeout = 1.0
    host = probe.capture()
    assert (host.gpu_state, host.gpus) == ("probe_failed", ())


def test_invalid_utf8_is_rejected():
    with pytest.raises(ProbeFailed):
        parse_gpus(b"0, \xff, 100, 50, 550\n")


def test_memory_and_missing_directories(tmp_path):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:       16384 kB\nMemAvailable:    8192 kB\n", encoding="utf-8")
    probe = HostProbe(
        {"workspace_objects": str(tmp_path / "missing")},
        gpu_command=(),
        meminfo=meminfo,
        cpuinfo=tmp_path / "absent",
    )
    host = probe.capture()
    assert (host.memory_total_bytes, host.memory_available_bytes) == (16384 * 1024, 8192 * 1024)
    assert host.disks == {} and host.cpu_model
    assert GIB > 0
