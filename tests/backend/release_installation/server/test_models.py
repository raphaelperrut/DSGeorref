"""The AI models a person leaves for the system to bring (EPIC-113 Lote 6, ADR-084)."""

import hashlib
import importlib.util
import io
import json
import shutil
import types
from importlib import metadata
from pathlib import Path

import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import ops_server
from dsgeorref.contexts.operator_experience.adapters.cli.language import Messages
from dsgeorref.contexts.release_installation.adapters.server import installing, models
from dsgeorref.contexts.release_installation.domain.server.config import SetupError
from test_server import ROOT, _run, clean_environment  # noqa: F401

WEIGHTS = b"os pesos publicados"
READY = {"sparse_model": ("disk.onnx", "fused.onnx"), "semidense_model": ("a.onnx", "b.onnx")}


@pytest.fixture
def published(tmp_path, monkeypatch):
    """Small models, and an internet that has them; what was asked of it is kept."""
    packs, asked = tmp_path / "packs", types.SimpleNamespace(urls=[], ran=[], changed=b"")
    packs.mkdir()
    for name, files in READY.items():
        rows = [{"name": f, "bytes": len(f), "sha256": hashlib.sha256(f.encode()).hexdigest(),
                 "url": f"https://exemplo/{f}"} for f in files]  # fmt: skip
        (packs / f"{models.MODELS[name]}.json").write_text(json.dumps({"files": rows}))

    def download(url, timeout):
        asked.urls.append(url)
        return io.BytesIO(url.rsplit("/", 1)[1].encode() + asked.changed)

    def run(command, **_):
        asked.ran.append(command)
        if str(models.CONVERTER) in command:
            for file in READY["semidense_model"]:
                (Path(command[-1]) / file).write_bytes(file.encode())
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(models, "PACKS", packs)
    monkeypatch.setattr(models, "ROOM", 0)
    monkeypatch.setattr(models.urllib.request, "urlopen", download)
    monkeypatch.setattr(models.subprocess, "run", run)
    return asked


@pytest.mark.usefixtures("clean_environment")
def test_left_blank_the_system_brings_both_and_says_so(options, published):
    blank = {"sparse-model": "", "semidense-model": ""}
    code, _out, said = _run(options, **blank)
    assert code == 0, said
    config, _ = installing.installed(options.folder)
    for name, files in READY.items():
        folder = models.place(options.folder, name)
        assert config.paths[name] == str(folder)
        assert sorted(p.name for p in folder.iterdir()) == sorted(files)
    assert "baixando o DISK + LightGlue" in said and "LoFTR instalado e conferido" in said
    kept = {p.name for p in (options.folder / models.FOLDER).iterdir()}
    assert kept == set(models.MODELS.values())  # the weights and the converter left

    # run again, what is whole is not brought again; what was damaged is
    before = len(published.urls)
    assert _run(options, **blank)[0] == 0 and len(published.urls) == before
    (models.place(options.folder, "sparse_model") / "disk.onnx").write_bytes(b"cortado")
    assert _run(options, **blank)[0] == 0 and len(published.urls) == before + 2


@pytest.mark.usefixtures("clean_environment")
def test_what_is_not_the_checked_model_is_not_kept(options, published):
    published.changed = b"outra coisa"
    code, _out, said = _run(options, **{"sparse-model": ""})
    assert code == 1 and "não saíram iguais" in said
    assert not any((options.folder / models.FOLDER).iterdir())
    # corrected, it goes on with the answers it already had
    published.changed = b""
    assert _run(options, **{"sparse-model": ""})[0] == 0


def test_each_failure_has_its_reason_and_leaves_nothing(tmp_path, published, monkeypatch):
    def refused(code, name="semidense_model"):
        with pytest.raises(SetupError) as error:
            models.bring(tmp_path, name, lambda _: None)
        assert error.value.code == code
        assert not any((tmp_path / models.FOLDER).iterdir())
        return error.value.values

    def offline(*_, **__):
        raise OSError("sem internet")

    with monkeypatch.context() as patch:
        patch.setattr(models.urllib.request, "urlopen", offline)
        assert "sem internet" in str(refused("model_download", "sparse_model")["reason"])
    with monkeypatch.context() as patch:
        failed = types.SimpleNamespace(returncode=1, stdout="", stderr="x\nsem espaço\n")
        patch.setattr(models.subprocess, "run", lambda *_, **__: failed)
        assert refused("model_convert")["reason"] == "sem espaço"
    monkeypatch.setattr(models, "ROOM", shutil.disk_usage(tmp_path).total * 2)
    refused("model_room")


def test_a_person_may_type_a_folder_leave_it_blank_or_keep_the_one_before(tmp_path, capsys):
    typed = iter([str(tmp_path / "nada"), str(tmp_path), "", ""])
    given = types.SimpleNamespace(folder=str(tmp_path / "s"), sparse_model=None)
    q = ops_server.Questions(given, Messages("pt-BR"), lambda _: next(typed), lambda _: "")
    assert q.model("sparse_model", None) == str(tmp_path)  # the first one is not there
    assert "Não encontrado" in capsys.readouterr().out
    own = str(models.place(tmp_path / "s", "sparse_model"))
    assert q.model("sparse_model", None) == own
    assert q.model("sparse_model", str(tmp_path)) == str(tmp_path)
    assert q.model("sparse_model", own) == own  # nothing is asked: it is the system's


def test_the_engine_is_only_brought_when_there_is_none(monkeypatch):
    spec = importlib.util.spec_from_file_location("b", ROOT / "infra/server/bibliotecas.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    guide = (ROOT / "infra/ai/README.md").read_text("utf-8")
    assert all(line in guide for line in (*module.CPU, *module.CARD))

    def version(name):
        if name != here:
            raise metadata.PackageNotFoundError
        return "1"

    monkeypatch.setattr(module.metadata, "version", version)
    here = "onnxruntime-gpu"
    assert module.engine() == ()
    here = ""
    for card, expected in (("nvidia-smi", module.CARD), (None, module.CPU)):
        monkeypatch.setattr(module.shutil, "which", lambda _, found=card: found)
        assert module.engine() == expected
