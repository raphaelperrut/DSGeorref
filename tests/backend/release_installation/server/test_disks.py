"""The folder window of the server's own computer, its disks and the space of a copy (EPIC-032)."""

import json
import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from dsgeorref.contexts.release_installation.adapters.server import disks, lots


def test_the_window_gives_the_folder_chosen_or_nothing(monkeypatch):
    window = disks.FolderWindow()
    if not disks.WINDOWS:
        with pytest.raises(OSError):
            window.choose("pt-BR")
    monkeypatch.setattr(disks, "WINDOWS", True)
    say = "import sys; sys.stdout.buffer.write({}.encode())"
    monkeypatch.setattr(disks, "WINDOW", say.format("('/fotos/Avião de ' + sys.argv[1])"))
    assert window.choose("pt-BR") == str(Path("/fotos/Avião de Pasta das fotos"))
    monkeypatch.setattr(disks, "WINDOW", say.format("''"))
    assert window.choose("en") is None  # closed without choosing
    monkeypatch.setattr(disks, "WINDOW", "raise SystemExit(1)")
    with pytest.raises(OSError):
        window.choose("en")


def test_there_is_one_window_and_it_closes_with_the_server(monkeypatch):
    monkeypatch.setattr(disks, "WINDOWS", True)
    monkeypatch.setattr(disks, "WINDOW", "import time; time.sleep(60)")
    window, ended = disks.FolderWindow(), []

    def wait():
        try:
            window.choose("en")
        except OSError as error:
            ended.append(error)

    thread = threading.Thread(target=wait)
    thread.start()
    while window._open is None:
        assert thread.is_alive()
    with pytest.raises(OSError):
        window.choose("en")
    window.close()
    thread.join(10)
    assert len(ended) == 1
    window.close()  # nothing is open: nothing happens


def test_only_who_is_at_the_server_opens_its_window():
    at = {"client": ("10.0.0.5", 51000), "server": ("10.0.0.5", 8443)}
    assert disks.same_computer(at)
    assert not disks.same_computer(at | {"client": ("10.0.0.9", 51000)})
    assert not disks.same_computer({"client": None, "server": ("10.0.0.5", 8443)})


def test_in_windows_every_disk_that_answers_is_offered(monkeypatch, tmp_path):
    kinds = {"C:\\": 3, "D:\\": 5, "E:\\": 3, "F:\\": 2, "Z:\\": 4}
    asked = SimpleNamespace(kernel32=SimpleNamespace(GetDriveTypeW=lambda d: kinds.get(d, 1)))
    monkeypatch.setattr(disks, "WINDOWS", True)
    monkeypatch.setattr(disks, "import_module", lambda _: SimpleNamespace(windll=asked))
    monkeypatch.setattr(disks, "disk_of", lambda _: Path("E:\\"))
    monkeypatch.setattr(disks.os.path, "isdir", lambda d: str(d) != "Z:\\")  # it is off
    assert [str(d) for d in disks.disks(tmp_path)] == ["E:\\", "C:\\", "F:\\"]


@pytest.mark.parametrize(
    ("copied", "spare", "missing"), [(0, 0, 0), (30, 0, 0), (60, 0, 10), (60, 5, 5), (60, 10, 0)]
)
def test_the_copy_counts_in_the_space_of_the_output_disk(
    monkeypatch, tmp_path, copied, spare, missing
):
    """And so does what leaves by itself when a lot does not fit (ADR-093 D4)."""
    disk = {"disk": str(tmp_path), "free_bytes": 200, "reserve_bytes": 50, "peak_likely": 100,
            "stays_likely": 40, "verdict": "fits", "missing_bytes": 0}  # fmt: skip
    report = json.dumps({"disks": [disk], "memory": {"verdict": "fits"}})
    monkeypatch.setattr(lots.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=report))
    found = lots.needed(tmp_path, [], tmp_path, copied, spare)
    assert found == {"fits": not missing, "needed": 100 + copied, "stays": 40,
                     "missing": missing, "enough_memory": True}  # fmt: skip


def test_the_window_is_a_whole_program():
    compile(disks.WINDOW, "window", "exec")
    assert os.path.isabs(sys.executable)
