"""The scripts of infra/lots as the queue starts, reads and stops them (ADR-081)."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from dsgeorref.contexts.job_orchestration.adapters.lots import process, reviewed
from dsgeorref.contexts.job_orchestration.application.lots.ports import Server
from dsgeorref.contexts.job_orchestration.domain.lots import stages
from dsgeorref.contexts.job_orchestration.domain.lots.model import folder_name

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
EMAIL = "pessoa@exemplo.gov.br"
SHELL = shutil.which("pwsh")


def _scripts():
    return "".join(p.read_text("utf-8-sig") for p in sorted((ROOT / "infra/lots").glob("*.ps1")))


def test_every_stage_and_reason_is_in_the_scripts_that_say_it():
    text = _scripts()
    for opening, stage in stages.OPENS:
        assert stage in stages.STAGES
        if match := re.fullmatch(r"== ([a-z-]+) ", opening):
            command = match[1]  # said by `Ops "command"`, or by the script itself
            assert f'Ops "{command}"' in text or f'Write-Host "== {command} ' in text, opening
        else:
            assert f'Write-Host "{opening}' in text, opening
    assert {stage for _o, stage in stages.OPENS} == set(stages.STAGES)
    for words, _code in stages.FAILURES:
        assert f'throw "{words}' in text, words
    assert 'Write-Host "-- rodada $k"' in text
    source = "".join(p.read_text("utf-8") for p in (ROOT / "src/geo").rglob("*.py"))
    assert "}/{len(wanted)} folhas" in source and "}/{len(wanted)} pares" in source


def test_a_lot_only_goes_forward():
    now = stages.Progress()
    seen = []
    for line in (
        "=== o lote cabe?", "=== 1 de 2: onde o lote cai", "== relative-mosaic -> a",
        "sobreposições: 5/10 pares", "== reference-triage -> b", "triagem loftr: 50/3055 folhas",
        "triagem loftr: folha 2336: falhou", "== relative-mosaic-locate -> c",
        "== lot-references (tentativa 1 de 6) -> d", "CENA.tif: 1,2 GB de 2,4 GB (50%) · 3 MB/s",
        "== lot-manifest -> e", "-- rodada 2", "== georef-render -> f",
        "=== revisáveis de terreno plano (3 fotos sem arquivo)",
        "=== vizinhas como referência, passada 1 (2 fotos sem arquivo)",
        "== lot-manifest -> outra vez", "=== pasta de saída -> g",
    ):  # fmt: skip
        now = now.after(line)
        seen.append((now.stage, now.round, now.done, now.total))
    assert [s for k, (s, *_r) in enumerate(seen) if k == 0 or s != seen[k - 1][0]] == [
        None, *stages.STAGES]  # fmt: skip
    assert seen[3] == ("mosaic", None, 5, 10) and seen[5] == ("search", None, 50, 3055)
    assert seen[6] == seen[5] and seen[7][2:] == (None, None)
    assert seen[9] == ("imagery", None, 50, 100) and seen[11] == ("matching", 2, None, None)


def test_the_matching_says_the_images_and_what_it_does_now():
    now, seen = stages.Progress(), []
    for line in (
        "=== continua de onde parou: rodada-0", "== lot-manifest -> a", "casamento: 3/14 fotos",
        "== georef-estimation-sweep -> b", "-- rodada 1", "-- fonte landsat-tm",
        "== georef-render -> c", "arquivos: 5/8 fotos", "== lot-report -> d",
    ):  # fmt: skip
        now = now.after(line)
        seen.append((now.source, now.round, now.doing, now.done))
    assert seen[1:4] == [("cbers4a-wpm-pan", None, "preparing", None),
                         ("cbers4a-wpm-pan", None, "preparing", 3),
                         ("cbers4a-wpm-pan", None, "first_ai", None)]  # fmt: skip
    assert seen[4][0] is None and seen[7] == ("landsat-tm", 1, "writing", 5)
    assert seen[8] == ("landsat-tm", 1, "writing", None) and now.resumed
    text = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "infra/lots").glob("*.ps1"))
    assert stages.GOES_ON in text and "-- fonte " in text
    assert all(command in text for command in stages.DOING), "um comando que nenhum roteiro chama"


def test_a_name_becomes_a_folder_any_windows_accepts():
    for name, folder in (
        ("Lote 1", "Lote_1"), ("Vão do Paranã / norte", "Vao_do_Parana_norte"),
        ("..\\..\\x", "x"), ("CON", "lote_CON"), ("***", "lote_"), ("a" * 60, "a" * 40),
    ):  # fmt: skip
        assert folder_name(name) == folder


def test_what_goes_to_the_scripts_has_no_secret_and_the_email_has_one_place(monkeypatch):
    monkeypatch.setenv("DSGEOREF_IDENTITY_DSN", "postgresql://x:segredo@y/z")
    given = process.environment(os.environ, EMAIL)
    assert [k for k in given if k.startswith("DSGEOREF_")] == ["DSGEOREF_INPE_EMAIL"]
    assert "segredo" not in json.dumps(given)


@pytest.fixture
def copy(tmp_path):
    """A repository with the real lote.ps1 and a lote-completo.ps1 that does what is told."""
    if SHELL is None:
        if os.environ.get("CI"):
            pytest.fail("the CI has PowerShell")
        pytest.skip("pwsh not found")
    root = tmp_path / "repo"
    for folder in ("infra/server", "infra/lots", ".venv/Scripts"):
        (root / folder).mkdir(parents=True)
    shutil.copy(ROOT / "infra/server/lote.ps1", root / "infra/server")
    text = (ROOT / "infra/lots/lote-completo.ps1").read_text("utf-8-sig")
    declared = text[text.index("param(") : text.index("\n)\n") + 3]
    (root / "infra/lots/lote-completo.ps1").write_text(
        declared
        + """
Write-Host "=== 1 de 2: onde o lote cai em $Fotos, $GsdFoto, $Decada, $($Cuda), $SemAtualizar"
$Guarda = "$env:DSGEOREF_SCENE_STORE $env:DSGEOREF_SCENE_LOT"
Write-Host "região $($Regiao -join '+') $($Regiao.Count) $SeguirMesmoAssim $Guarda"
Write-Host "projeto $(Test-Path $Projeto) $(Split-Path $Projeto -Leaf)"
if ($Lote -like "*parar") { throw "o lote não cabe: libere  espaço" }
if ($Lote -like "*longo") { & .venv\\Scripts\\python -c "import time; time.sleep(600)" }
""",
        encoding="utf-8",
    )
    python = root / ".venv/Scripts/python"
    python.write_text(
        '#!/bin/sh\ncase "$*" in *project-setup*) touch "$5"; echo "{}";; '
        f'*) exec "{sys.executable}" "$@";; esac\n'
    )
    python.chmod(0o755)
    return root


def _start(copy, tmp_path, monkeypatch, kind=""):
    monkeypatch.setattr(process, "ROOT", copy)
    names = ("mosaic", "analysis", "sparse_model", "semidense_model", "output")
    paths = dict.fromkeys(names, "/x")
    server = Server(paths | {"terrain": "/mdt"}, tmp_path / "instalado", False)
    output = tmp_path / "saida/lote"
    lot = {"id": uuid.uuid4(), "photos_path": "/fotos com espaço", "gsd_m": 2.54, "decade": 1960,
           "photo_type": "ast10", "output_path": str(output),
           "region_sheets": ["2336"] if kind == "l" else [], "proceed": kind == "l"}  # fmt: skip
    launcher = process.ScriptLauncher(copy / "infra/server/lote.ps1")
    monkeypatch.setattr(
        process, "request_of", lambda a, b, real=process.request_of: real(a, b) | {"Lote": kind}
    )
    return launcher, lot, output, launcher.start(lot, server, EMAIL)


def test_the_script_of_the_server_runs_the_whole_lot(copy, tmp_path, monkeypatch):
    _launcher, _lot, output, run = _start(copy, tmp_path, monkeypatch, "l")
    said = list(run.lines())
    assert run.process.wait(20) == 0, said
    assert "=== 1 de 2: onde o lote cai em /fotos com espaço, 2.54, 1960, False, True" in said
    # the scenes are kept for the next lots (EPIC-061)
    assert "região 2336 1 True /x/cenas-guardadas l" in said
    project = next(line for line in said if line.startswith("projeto"))
    assert re.fullmatch(r"projeto True ast10-[0-9a-f]{8}\.json", project)
    assert said[-1] == "::pronto"
    kept = (output / process.LOG).read_text("utf-8")
    assert kept.splitlines() == said
    everything = "".join(p.read_text("utf-8") for p in output.iterdir() if p.is_file())
    assert EMAIL not in everything  # it goes by the environment alone


def test_the_output_folder_is_made_again_with_the_review(copy, tmp_path, monkeypatch):
    for name in ("lote-exportar.ps1", "lote-saida.ps1", "lote-calor.ps1"):
        shutil.copy(ROOT / "infra/lots" / name, copy / "infra/lots")
    python = copy / ".venv/Scripts/python"
    made = '{"packages": [{"id": "entrega", "status": "made"}]}'
    python.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{tmp_path}/pedido"\n'
                      f"echo '{made}'\n")  # fmt: skip
    monkeypatch.setattr(reviewed, "ROOT", copy)
    lot = tmp_path / "saida/Lote 1"
    for k, name in enumerate(("cascata", "cascata-2", "cascata-4")):
        (lot / name / "entrega/final").mkdir(parents=True)
        (lot / name / "entrega/final/a_georref.render.json").write_text("{}")
        told = lot / name / "completar.json"
        places = "posicoes-que-faltam.json" if k == 2 else "posicoes.json"
        order = {"Lote": "lote-1", "Alternativas": str(lot / "x"), "Posicoes": str(lot / places)}
        told.write_text(json.dumps(order))
        os.utime(told, (1_800_000_000 + k, 1_800_000_000 + k))
    (lot / "cascata-3").mkdir()  # one that did not end
    (lot / "revisao.json").write_text("{}")
    assert reviewed.export(lot)
    asked = (tmp_path / "pedido").read_text("utf-8").splitlines()
    assert Path(asked[asked.index("lot-package") + 1].replace("\\", "/")).parts[-3] == "cascata-2"
    assert Path(asked[asked.index("--review") + 1]) == lot / "revisao.json"
    assert asked[asked.index("--folder-name") + 1] == "entrega"
    assert "=== pasta de saída" in (lot / "registro.txt").read_text("utf-8")
    assert not reviewed.export(tmp_path / "sem lote")
    # the folder of the lot was moved after it was ready (EPIC-037): its own files are looked for
    # where they are now, and what is out of it stays as it was written
    (lot / "pedido.json").write_text(json.dumps({"Saida": str(lot)}))
    moved = tmp_path / "outro lugar/Lote 1"
    moved.parent.mkdir()
    lot.rename(moved)
    assert reviewed.export(moved)
    asked = (tmp_path / "pedido").read_text("utf-8").splitlines()
    assert Path(asked[asked.index("--positions") + 1]) == moved / "posicoes.json"


def test_the_reason_of_a_stop_comes_whole(copy, tmp_path, monkeypatch):
    _launcher, _lot, _output, run = _start(copy, tmp_path, monkeypatch, "parar")
    said = list(run.lines())
    assert "região  0 False /x/cenas-guardadas parar" in said
    assert run.process.wait(20) == 1 and said[-1] == "::erro o lote não cabe: libere espaço"
    assert stages.failure(said[-1])[0] == "does_not_fit"


def test_stopping_ends_everything_and_an_orphan_is_found(copy, tmp_path, monkeypatch):
    launcher, lot, output, run = _start(copy, tmp_path, monkeypatch, "longo")
    in_use = output / process.IN_USE
    lines = run.lines()
    while not next(lines).startswith("projeto"):
        pass
    time.sleep(1)
    assert process.held(in_use)  # still working: another server must not start on top of it
    launcher.clear(lot | {"process_id": run.pid})
    assert not process.held(in_use) and run.process.wait(20) != 0
    assert [*lines] == []  # nothing it started is still there to say anything
    launcher.clear(lot | {"process_id": 1})  # the file is free: whoever has that number now stays


def test_the_photos_are_counted_from_what_is_on_disk(tmp_path):
    assert process.ScriptLauncher().counts(tmp_path) == (None, None)
    (tmp_path / "onde").mkdir()
    places = '{"schema_version": "1.0.0", "photos": [1, 2, 3]}'
    (tmp_path / "onde/posicoes.json").write_text(places, "utf-8-sig")
    for folder, many in (("cascata", 1), ("cascata-2", 2)):
        final = tmp_path / folder / "entrega/final"
        final.mkdir(parents=True)
        for k in range(many):
            (final / f"f{k}_georref.render.json").write_text("{}")
        time.sleep(0.02)
    assert process.ScriptLauncher().counts(tmp_path) == (3, 2)


SEARCHER = """#!{python}
import json, sys
from pathlib import Path
a = [x.replace(chr(92), "/") for x in sys.argv[4:]]
command, given = a[0], a[1:]
value = lambda name: given[given.index(name) + 1]
def write(path, document):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(document))
if command == "lot-preflight":
    print(json.dumps({{"problems": ["x"]}})); sys.exit(1)
if command in ("relative-mosaic", "relative-mosaic-groups"):
    write(value("--out") + "/mosaico-relativo.json",
          {{"mosaics": [{{"id": "g", "raster": "m.tif", "raster_sha256": "x"}}]}})
    write(value("--out") + "/m.tif", 0)
    print(json.dumps({{"groups": [{{"id": "g", "photos": 2, "component": "g", "reason": ""}}]}}))
if command == "relative-mosaic-verify":
    print("{{}}")
if command == "relative-mosaic-locate":
    done = Path(value("--searches")) / "g-brasil/triagem.json"
    if not done.is_file():
        print(json.dumps({{"next": {{"group": "g", "near": None, "turn": None,
                                     "out": str(done.parent)}}}})); sys.exit(3)
    found = json.loads(done.read_text())["found"]
    write(value("--out"), {{"photos": [1, 2] if found else [], "groups": [], "sheets": [],
          "area": {{"bounds": [1, 2], "margin_km": 1}}, "without_position": []}})
    print(json.dumps({{"next": None}}))
if command == "reference-triage":
    around = [given[k + 1] for k, x in enumerate(given) if x == "--around"]
    with open("{log}", "a") as log:
        log.write(json.dumps([around, Path(value("--profile")).stem]) + "\\n")
    write(value("--out") + "/triagem.json", {{"found": not around or around == ["2336"]}})
    print(json.dumps({{"complete": True}}))
"""


@pytest.mark.parametrize(
    ("region", "seen"),
    (
        ("2336", [["2336"]]),  # there: the country is never searched
        ("9", [["9"], []]),  # not there: the country comes next, and only once
        ("", [[]]),
    ),
)
def test_a_region_is_searched_first_and_the_country_only_without_it(copy, tmp_path, region, seen):
    log = tmp_path / "buscas.txt"
    python = copy / ".venv/Scripts/python"
    python.write_text(SEARCHER.format(python=sys.executable, log=log))
    for name in ("lote-nacional.ps1", "lote-cabe.ps1"):
        shutil.copy(ROOT / "infra/lots" / name, copy / "infra/lots")
    photos = tmp_path / "fotos"
    photos.mkdir()
    for k in range(2):
        (photos / f"f{k}.tif").write_bytes(b"x")
    command = [SHELL, "-NoProfile", "-File", str(copy / "infra/lots/lote-nacional.ps1"),
               "-Fotos", str(photos), "-GsdFoto", "2.54", "-Saida", str(tmp_path / "onde"),
               *(x for n in ("Brasil", "Analise", "Pack", "PackLoftr") for x in (f"-{n}", "/x")),
               *(("-Regiao", region) if region else ())]  # fmt: skip
    for _again in range(2):  # the same command goes on from where it was
        done = subprocess.run(command, cwd=copy, capture_output=True, text=True, check=False)
        assert done.returncode == 0, done.stdout + done.stderr
    asked = [json.loads(line) for line in log.read_text().splitlines()]
    assert [around for around, _profile in asked] == seen, done.stdout
    assert all(p.startswith("triagem-em-volta" if a else "triagem-nacional") for a, p in asked)


@pytest.mark.parametrize("fails", [False, True])
def test_a_photo_of_the_adjustment_has_its_record_and_never_waits_for_it(tmp_path, fails):
    """EPIC-049: the attempts of lote-completar.ps1 write where they came from too."""
    if SHELL is None:
        if os.environ.get("CI"):
            pytest.fail("the CI has PowerShell")
        pytest.skip("pwsh not found")
    text = (ROOT / "infra/lots/lote-completar.ps1").read_text("utf-8-sig")
    enter = text[text.index("function Entrar(") :]
    script = tmp_path / "entrar.ps1"
    script.write_text(
        f"""
function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {{
    Write-Host "== $Comando $($Argumentos -join ' ')"
    if ($Comando -eq "georef-provenance" -and ${fails}) {{ throw "sem disco" }}
}}
function Pares() {{ return @("--pair", "a") }}
function Confirmar() {{ return 1 }}
{enter[: enter.index(chr(10) + "}" + chr(10)) + 3]}
$entraram = Entrar "ajuste-1-loftr" "m.json" "C" "V" "R" "-loftr" @("a")
Write-Host "entraram $entraram"
""",
        encoding="utf-8",
    )
    done = subprocess.run(
        [SHELL, "-NoProfile", "-File", str(script)], capture_output=True, text=True, timeout=60
    )
    said = done.stdout.splitlines()
    record = "== georef-provenance m.json --candidates C --verdicts V --out R\\proveniencia-loftr"
    assert record in said and said[-1] == "entraram 1", done.stdout + done.stderr
    assert ("   sem o registro da origem: sem disco" in said) == fails


def test_a_lot_is_done_again_from_its_package_by_one_command(copy, tmp_path):
    """EPIC-049 Lote 2 (ADR-090 D5)."""
    shutil.copy(ROOT / "infra/lots/lote-refazer.ps1", copy / "infra/lots")
    row = {"class": "identical", "why": None}
    points = {"class": "close", "why": None, "p95_m": 1.25}
    lost = {"class": "not_done", "why": "a.tif não está nas pastas informadas"}
    report = {"ok": False, "left_out": [{"name": "c", "reason": "sem casamento"}], "photos": [
        {"name": "a", "image": row, "matching": points}, {"name": "b", "image": lost}]}  # fmt: skip
    (tmp_path / "resposta.json").write_text(json.dumps(report), encoding="utf-8")
    python = copy / ".venv/Scripts/python"
    python.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{tmp_path}/pedido"\n'
                      f'cat "{tmp_path}/resposta.json"\nexit 3\n')  # fmt: skip
    package = tmp_path / "um lote.zip"
    package.write_bytes(b"x")
    base = [SHELL, "-NoProfile", "-File", str(copy / "infra/lots/lote-refazer.ps1"), "-Pacote",
            str(package), "-Fotos", "/fotos", "-Saida", str(tmp_path / "novo")]  # fmt: skip

    def ran(*more):
        return subprocess.run([*base, *more], cwd=copy, capture_output=True, text=True, timeout=60)

    done = ran("-Casamento", "-Cenas", "/cenas", "-Modelos", "/ia", "-Foto", "a")
    assert done.returncode == 3, done.stderr
    assert (tmp_path / "pedido").read_text().splitlines() == [
        *("-m", "dsgeorref", "ops", "lot-reproduce", str(package), "--photos", "/fotos"),
        *("--out", str(tmp_path / "novo"), "--photo", "a", "--matching", "--scenes", "/cenas"),
        *("--pack-dir", "/ia"),
    ]
    said = done.stdout.splitlines()
    assert said[0] == "a: imagem igual; casamento perto, até 1.25 m em 95% da foto"
    assert said[1] == "b: imagem não deu para refazer (a.tif não está nas pastas informadas)"
    assert said[2] == "c: fora do pacote (sem casamento)"
    assert ran("-Casamento").returncode != 0  # without the scenes there is nothing to match


def test_the_scenes_of_the_old_lots_are_kept_by_a_script(copy, tmp_path):
    """EPIC-061, ADR-093 D6: what the script asks, and what it says back."""
    shutil.copy(ROOT / "infra/server/guardar-cenas.ps1", copy / "infra/server")
    report = {"ok": False, "store": "x", "stored_bytes": 2_900_000_000, "freed_bytes": 230_000_000,
              "lots": [{"lot": "/saida/Lote 1", "scenes": ["A", "B"], "bytes": 2_900_000_000}],
              "problems": ["/saida/Lote 1/c.tif: o tamanho não é o do catálogo"]}  # fmt: skip
    python = copy / ".venv/Scripts/python"
    python.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{tmp_path}/pedido"\n'
                      f"echo '{json.dumps(report)}'\nexit 3\n")  # fmt: skip
    installed = tmp_path / "instalado"
    installed.mkdir()
    (installed / "servidor.json").write_text(json.dumps({"paths": {"output": "/saida"}}))
    script = str(copy / "infra/server/guardar-cenas.ps1")
    command = f"& '{script}' -Pasta '{installed}' -Lotes /outra, '/mais uma'"
    run = subprocess.run([SHELL, "-NoProfile", "-Command", command], capture_output=True,
                         text=True, timeout=60, check=False)  # fmt: skip
    assert run.returncode == 0, run.stderr
    asked = (tmp_path / "pedido").read_text("utf-8").splitlines()
    assert asked[2:9] == ["ops", "scene-store-adopt", "/saida/cenas-guardadas", "--lots",
                          "/saida", "/outra", "/mais uma"]  # fmt: skip
    assert "/saida/Lote 1: 2 cenas, 2,9 GB" in run.stdout and "de fora: " in run.stdout
    assert "Guardadas: 2,9 GB, sem ocupar de novo. O disco ganhou 0,2 GB de volta." in run.stdout


@pytest.mark.parametrize("freed", [5_000_000_000, 0])
def test_a_lot_that_does_not_fit_frees_the_scenes_nobody_uses_first(copy, tmp_path, freed):
    """EPIC-061, ADR-093 D4: only what is missing is asked, and only then counted again."""
    shutil.copy(ROOT / "infra/lots/lote-cabe.ps1", copy / "infra/lots")
    fits = {"photos": 14, "memory": {"verdict": "fits", "steps": []}}
    disk = {"disk": "/saida", "peak_likely": 9, "peak_high": 9, "stays_likely": 9,
            "free_bytes": 9, "reserve_bytes": 9, "missing_bytes": 4_000_000_000}  # fmt: skip
    told = {name: json.dumps(fits | {"disks": [disk | {"verdict": name}]})
            for name in ("does_not_fit", "fits")}  # fmt: skip
    python = copy / ".venv/Scripts/python"
    asked = tmp_path / "pedidos"
    python.write_text(f"""#!/bin/sh
printf '%s\\n' "$*" >> "{asked}"
case "$*" in
  *scene-store-free*) echo '{{"freed_bytes": {freed}}}'; exit 0;;
esac
if [ {freed} -gt 0 ] && grep -q scene-store-free "{asked}"; then echo '{told["fits"]}'; exit 0; fi
echo '{told["does_not_fit"]}'; exit 3
""")
    script = str(copy / "infra/lots/lote-cabe.ps1")
    run = subprocess.run(
        [SHELL, "-NoProfile", "-Command", f"& '{script}' -Fotos /fotos -Saida /saida"], cwd=copy,
        capture_output=True, text=True, timeout=60, check=False,
        env=os.environ | {"DSGEOREF_SCENE_STORE": "/saida/cenas-guardadas"},
    )  # fmt: skip
    lines = asked.read_text("utf-8").splitlines()
    assert "--store /saida/cenas-guardadas" in lines[0]
    want = "scene-store-free /saida/cenas-guardadas --bytes 4000000000 --disk /saida"
    assert lines[1].endswith(want) and len(lines) == (3 if freed else 2)
    assert (run.returncode == 0) is bool(freed), run.stdout + run.stderr
    assert ("saíram cenas guardadas que nenhum lote usa, 4,7 GB" in run.stdout) is bool(freed)
