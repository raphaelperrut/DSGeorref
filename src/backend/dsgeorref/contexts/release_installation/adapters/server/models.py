"""The two AI models of the server, brought and checked by the system (EPIC-113 Lote 6, ADR-084).

Who installs may leave their folders blank. DISK + LightGlue is published ready: its files are
downloaded. LoFTR is published as weights: they are downloaded and converted in a Python
environment of its own, made for this and deleted at the end. Nothing goes into its place unless
the size and the SHA-256 of every file are the ones of `infra/ai/model-packs`.
"""

import hashlib
import json
import os
import shutil
import subprocess  # nosec B404
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dsgeorref.contexts.release_installation.domain.server.config import SetupError

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
PACKS = ROOT / "infra/ai/model-packs"
MODELS = {
    "sparse_model": "disk-lightglue-onnx-1.0.0",
    "semidense_model": "loftr-outdoor-onnx-1.0.0",
}
CONVERTER = ROOT / "tools/modelpacks/export_loftr_onnx.py"
NEEDED = ("torch==2.16.0", "kornia==0.9.2", "onnx==1.24.0", "onnxscript==0.7.2")
FOLDER, MAKING = "modelos", ".fazendo"
# Of the environment that converts; it is all given back. Outside Windows, torch brings CUDA.
ROOM = (3 if sys.platform == "win32" else 8) * 1024**3
CHUNK, WAIT_S, CONVERT_S = 1 << 20, 60, 3600
Say = Callable[[str], None]


def place(folder: Path, name: str) -> Path:
    """Where the system keeps a model it brings itself."""
    return folder / FOLDER / MODELS[name]


def pending(folder: Path, name: str, path: Path) -> bool:
    """Whether this folder is the system's own, and still to be filled."""
    return name in MODELS and path == place(folder, name) and not _whole(name, path)


def _files(name: str) -> list[dict[str, Any]]:
    document = json.loads((PACKS / f"{MODELS[name]}.json").read_text(encoding="utf-8"))
    return [dict(file) for file in document["files"]]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def _whole(name: str, folder: Path) -> bool:
    return all(
        (folder / f["name"]).is_file()
        and (folder / f["name"]).stat().st_size == f["bytes"]
        and _sha256(folder / f["name"]) == f["sha256"]
        for f in _files(name)
    )


def _download(url: str, target: Path) -> None:
    if not url.startswith("https://"):
        raise SetupError("model_download", url=url, reason="https")
    try:
        with (
            urllib.request.urlopen(url, timeout=WAIT_S) as answer,  # nosec B310
            target.open("wb") as file,
        ):
            shutil.copyfileobj(answer, file, CHUNK)
    except (OSError, ValueError) as error:  # URLError, a time-out and a cut line are OSError
        raise SetupError("model_download", url=url, reason=error) from None


def _run(command: list[str]) -> None:
    """Nothing of the environment of the product goes with it."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    try:
        done = subprocess.run(  # nosec B603
            command, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL, timeout=CONVERT_S, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SetupError("model_convert", reason=error) from None
    if done.returncode != 0:
        said = (done.stderr or done.stdout).strip().splitlines()
        raise SetupError("model_convert", reason=said[-1] if said else done.returncode)


def _environment(folder: Path) -> Path:
    """An environment only to convert, with nothing kept from it in this computer."""
    python = folder / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if uv := shutil.which("uv"):  # an environment uv made has no pip
        _run([uv, "venv", "--quiet", "--python", sys.executable, str(folder)])
        _run([uv, "pip", "install", "--quiet", "--no-cache", "--python", str(python), *NEEDED])
    else:
        _run([sys.executable, "-m", "venv", str(folder)])
        _run([str(python), "-m", "pip", "install", "--quiet", "--no-cache-dir", *NEEDED])
    return python


def _converted(making: Path, url: str) -> None:
    if shutil.disk_usage(making).free < ROOM:
        raise SetupError("model_room", gb=ROOM // 1024**3, path=making)
    weights, apart = making / "loftr_outdoor.ckpt", making / "conversor"
    _download(url, weights)
    _run([str(_environment(apart)), str(CONVERTER), str(weights), str(making / "pronto")])


def bring(folder: Path, name: str, say: Say) -> None:
    """The model in its place, whole. What was in the way of it is only from an older try."""
    target = place(folder, name)
    if not pending(folder, name, target):
        return
    say(f"bringing_{name}")
    making = folder / FOLDER / MAKING
    shutil.rmtree(making, ignore_errors=True)
    ready = making / "pronto"
    ready.mkdir(parents=True)
    try:
        files = _files(name)
        if name == "semidense_model":
            _converted(making, files[0]["url"])
        else:
            for file in files:
                _download(file["url"], ready / file["name"])
        if not _whole(name, ready):
            raise SetupError("model_different", name=MODELS[name], path=target)
        shutil.rmtree(target, ignore_errors=True)
        ready.rename(target)
    finally:
        shutil.rmtree(making, ignore_errors=True)
    say(f"brought_{name}")
