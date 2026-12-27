"""A cascade that stopped goes on from its finished steps, to the same end (EPIC-113, ADR-086).

The real scripts, in PowerShell, with commands that only write what the next one reads.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SHELL = shutil.which("pwsh") or shutil.which("powershell")
SCRIPTS = ("lote-entrega.ps1", "lote-cascata.ps1", "lote-operacional.ps1", "lote-passo.ps1",
           "lote-saida.ps1")  # fmt: skip
# Each command writes what it was given to its --out, so that a step made from other things, or
# twice, is seen. The one whose number is in `parar` leaves half of it and dies.
COMMANDS = """#!{python}
import hashlib, json, os, sys
from pathlib import Path
a = [x.replace(chr(92), "/") for x in sys.argv[4:]]
command, given = a[0], a[1:]
log = Path(os.environ["REGISTRO"])
number = len(log.read_text().splitlines()) + 1 if log.exists() else 1
with log.open("a") as f:
    f.write(command + chr(10))
def value(name, default=None):
    return given[given.index(name) + 1] if name in given else default
def write(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    assert not path.exists(), path  # nothing is written over what was there
    path.write_text(document if isinstance(document, str) else json.dumps(document))
out, die = value("--out"), os.environ.get("PARAR") == str(number)
if command == "relative-mosaic-locate":
    Path(out).parent.mkdir(parents=True, exist_ok=True); Path(out).write_text("{{}}")
    print("{{}}"); sys.exit(0)
if command == "lot-references":
    found = {{"references": [str(Path(out) / "A.tif")], "problems": []}}
    print(json.dumps(found | {{"photos_without_scene": []}})); sys.exit(0)
PHOTOS = ("a", "b", "c")
stem = f"{{command}} " + " ".join(given)
if out and die:
    write(out + "/metade.txt" if not out.endswith(".json") else out, "metade")
if die:
    os.kill(os.getpid(), 9)
said, code = {{"ok": True}}, 0
manifest = {{"assets": [{{"asset_id": n, "role": "target", "path": f"fotos/{{n}}.tif"}}
                       for n in PHOTOS]}}
if command == "lot-manifest":
    write(out, manifest)
elif command == "reference-prepare":
    write(out + "/manifest.json", manifest)
    scene = {{"gsd_m": 30.0, "source_id": "landsat-tm"}}
    write(out + "/prepared.json", {{"pairs": ["p"], "prepared": [scene]}})
elif command == "reference-plan":
    write(out + "/plano.json", stem); said = {{"decision": "download"}}
elif command == "georef-escalate":
    write(out + "/run.json", stem); said = {{"available": True, "escalated": 1}}
elif command == "georef-render":
    for n in PHOTOS:
        write(f"{{out}}/{{n}}_georref.render.json", stem)
        write(f"{{out}}/{{n}}_georref_epsg_4674.tif", stem)
elif command == "gcps-export":
    write(out + "/p-v1.csv", stem)
elif command == "reference-next":
    code = 3 if Path(out).parent.name == "rodada-2" else 0
    write(out, stem)
elif command == "neighbour-check":
    last = [given[k + 1] for k, x in enumerate(given) if x == "--attempt"][-1]
    fits = {{"attempt": last, "pair_id": "p", "status": "agrees"}}
    write(out, {{"photos": [{{"photo_id": n, **fits}} for n in PHOTOS]}})
elif out:
    write(out if out.endswith(".json") else out + "/x.json", stem)
print(json.dumps(said)); sys.exit(code)
"""
COMPLETAR = """param([string]$Cascata, [string]$Alternativas, [string]$Lote,
    [Parameter(ValueFromRemainingArguments = $true)]$Resto)
if (Test-Path "$Cascata\\vizinhas-9.json") { throw "sobrou de antes" }
"{}" | Out-File "$Cascata\\completar.json"
"x" | Out-File "$Cascata\\vizinhas-9.json"
New-Item -ItemType Directory "$Alternativas\\$Lote-vizinhas-1" -ErrorAction Stop | Out-Null
"x" | Out-File "$Cascata\\entrega\\final\\entrou.txt"
if ($env:PARAR_COMPLETAR) { throw "parou no completar" }
"""


@pytest.fixture
def lot(tmp_path):
    if SHELL is None:
        if os.environ.get("CI"):
            pytest.fail("the CI has PowerShell")
        pytest.skip("pwsh not found")
    root = tmp_path / "repo"
    (root / "infra").mkdir(parents=True)
    shutil.copytree(ROOT / "contracts", root / "contracts")
    for name in ("infra/quality-profiles", "infra/mosaic-profiles"):
        shutil.copytree(ROOT / name, root / name)
    (root / "infra/lots").mkdir()
    for name in SCRIPTS:
        text = (ROOT / "infra/lots" / name).read_text("utf-8")
        # a disk letter is what this computer does not have
        text = text.replace('(Split-Path $SaidaDir -Qualifier) + "\\"', '"/"')
        text = text.replace('(Split-Path $FotosDir -Qualifier) + "\\"', '"/"')
        (root / "infra/lots" / name).write_text(text, "utf-8")
    (root / "infra/lots/lote-cabe.ps1").write_text("")
    (root / "infra/lots/lote-limpar.ps1").write_text("")
    (root / "infra/lots/lote-completar.ps1").write_text(COMPLETAR)
    python = root / ".venv/Scripts/python"
    python.parent.mkdir(parents=True)
    python.write_text(COMMANDS.format(python=sys.executable))
    python.chmod(0o755)
    (root / "projeto.json").write_text("{}")

    def run(name, **told):
        home = tmp_path / name
        for folder in ("fotos", "onde/grupos"):
            (home / folder).mkdir(parents=True, exist_ok=True)
        (home / "onde/grupos/mosaico-relativo.json").write_text("{}")
        command = [SHELL, "-NoProfile", "-File", str(root / "infra/lots/lote-entrega.ps1"),
                   "-Fotos", str(home / "fotos"), "-Onde", str(home / "onde"), "-Decada", "1960",
                   "-Pack", "/p", "-PackLoftr", "/l", "-Projeto", "projeto.json",
                   "-Saida", str(home / "saida"), "-Lote", "lote"]  # fmt: skip
        log = home / "registro.txt"
        before = len(log.read_text().splitlines()) if log.exists() else 0
        done = subprocess.run(
            command, cwd=root, capture_output=True, text=True, check=False,
            env=os.environ | {"REGISTRO": str(log)} | told,
        )  # fmt: skip
        return done, log.read_text().splitlines()[before:]

    def left(name):
        """Everything there is at the end, by name, without the times nor the folder."""
        home = tmp_path / name / "saida"
        return {
            str(p.relative_to(home)): p.read_text("utf-8").replace(str(tmp_path / name), "")
            for p in home.rglob("*")
            if p.is_file() and p.name not in ("completado", "terminada")
            and not p.name.endswith(".pronto")
        }  # fmt: skip

    return run, left


def test_a_stopped_cascade_goes_on_and_ends_the_same(lot):
    run, left = lot
    whole, steps = run("inteiro")
    assert whole.returncode == 0, whole.stdout + whole.stderr
    assert "continua de onde parou" not in whole.stdout
    expected = left("inteiro")
    assert "cascata/entrega/final/a_georref_epsg_4674.tif" in expected
    assert "-- fonte landsat-tm" in whole.stdout
    order = steps.index("lot-manifest")
    # in the first round, moving to the second, in the middle of it, and at the last command
    for stop in (order + 3, steps.index("georef-escalate") + 3,
                 steps.index("reference-prepare") + 1, steps.index("reference-prepare") + 6,
                 len(steps)):  # fmt: skip
        name = f"parou-{stop}"
        cut, _ = run(name, PARAR=str(stop))
        assert cut.returncode != 0, cut.stdout
        again, more = run(name)
        assert again.returncode == 0, again.stdout + again.stderr
        assert "=== continua de onde parou" in again.stdout
        # only what was missing, besides the two that open every run
        assert more[2:] == steps[stop - 1 :], (stop, more)
        assert left(name) == expected


def test_what_comes_after_the_rounds_is_made_again_whole(lot):
    run, left = lot
    run("inteiro")
    cut, _ = run("parou", PARAR_COMPLETAR="1")
    assert cut.returncode != 0 and "parou no completar" in cut.stdout + cut.stderr
    again, more = run("parou")
    assert again.returncode == 0, again.stdout + again.stderr
    assert more[2:] == []  # every round was ready
    assert left("parou") == left("inteiro")


def test_a_finished_cascade_or_one_of_other_photos_is_never_gone_on_with(lot, tmp_path):
    run, _left = lot
    run("lote")
    again, _ = run("lote")
    assert again.returncode == 0 and "continua" not in again.stdout
    assert (tmp_path / "lote/saida/cascata-2/terminada").is_file()
    (tmp_path / "lote/saida/cascata-2/terminada").unlink()
    (tmp_path / "lote/saida/cascata-2/comecada.txt").write_text("outras fotos")
    other, _ = run("lote")
    assert other.returncode == 0 and "continua" not in other.stdout
    assert (tmp_path / "lote/saida/cascata-3/terminada").is_file()


def test_a_step_made_from_other_things_runs_again(lot, tmp_path):
    run, _left = lot
    _, steps = run("inteiro")
    run("lote", PARAR=str(len(steps)))
    mark = tmp_path / "lote/saida/cascata/rodada-0/verify.json.pronto"
    mark.write_text(json.dumps(json.loads(mark.read_text()) | {"entrada": "outra"}))
    again, more = run("lote")
    assert again.returncode == 0, again.stdout + again.stderr
    assert more[2:] == steps[steps.index("georef-verify") :]
