"""Whether a lot fits before it runs, and what each of its files is worth keeping for (EPIC-103
Lote 1, ADR-077, REQ-RMQ-001, REQ-RMQ-002)."""

import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.relative_mosaic.adapters import preflight_command as fit
from dsgeorref_geo.contexts.relative_mosaic.adapters.inventory_command import inventory_file
from dsgeorref_geo.contexts.relative_mosaic.adapters.preflight_command import preflight_file
from dsgeorref_geo.contexts.relative_mosaic.domain.budget import (
    GB,
    parse_budget_profile,
    scenes_over,
)
from dsgeorref_geo.contexts.relative_mosaic.domain.persistence import kind_of, parse_catalogue
from dsgeorref_geo.contexts.relative_mosaic.domain.profile import MosaicError

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts/contexts/relative_mosaic/geo/mosaico-relativo"
BUDGET = ROOT / "infra/mosaic-profiles/orcamento-0.2.0.json"
CATALOGUE = ROOT / "infra/mosaic-profiles/persistencia-0.3.0.json"
BENCHMARK = ROOT / "infra/benchmarks/mosaics/benchmark-epic-103-orcamento.json"
NAMES = ("foto_a", "foto_b", "foto_c")


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _valid(document: Any, contract: str) -> None:
    jsonschema.validate(document, _json(CONTRACT / f"{contract}.schema.json"))


def _put(path: Path, content: bytes | str | dict[str, Any] = b"") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, dict):
        content = json.dumps(content)
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    return path


@pytest.fixture
def photos(tmp_path: Path) -> Path:
    folder = tmp_path / "fotos"
    folder.mkdir()
    for name in NAMES:
        with rasterio.open(folder / f"{name}.tif", "w", driver="GTiff", width=400, height=300,
                           count=3, dtype="uint8") as out:  # fmt: skip
            out.write(np.zeros((3, 300, 400), np.uint8))
    return folder


@pytest.fixture
def computer(monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    """A computer of the test: GB free on the disk, and of memory."""
    has = {"free": 100.0, "total": 16.0, "available": 12.0}
    disk = SimpleNamespace(disk_usage=lambda _: SimpleNamespace(free=int(has["free"] * GB)))
    monkeypatch.setattr(fit, "shutil", disk)
    given = lambda: (int(has["total"] * GB), int(has["available"] * GB))  # noqa: E731
    monkeypatch.setattr(fit, "memory", given)
    return has


def _all(tmp_path: Path) -> dict[str, Any]:
    out = tmp_path / "saida"
    return {
        "profile": BUDGET, "search": out / "onde", "analysis": tmp_path / "analise",
        "scenes": out / "cbers", "cascade": out / "cascata", "gsd_m": 2.54,
    }  # fmt: skip


def test_relative_mosaic_resource_preflight_budgets_admission_and_no_quality_relaxation(
    photos: Path, tmp_path: Path, computer: dict[str, float]
) -> None:
    given = _all(tmp_path)
    out = tmp_path / "cabe.json"
    report, code = preflight_file(photos, given | {"out": out})
    made = _json(out)
    _valid(made, "lot-preflight")
    assert code == 0 and report["ok"] and made["verdict"] == "fits" and made["photos"] == 3
    assert made["units"] == {
        "pixel": 360_000, "sample": 1_080_000, "photo": 3, "scene": 1, "lot": 1
    }  # fmt: skip
    disk = made["disks"][0]
    assert disk["stays_likely"] < disk["peak_likely"] < disk["peak_high"]
    assert not (tmp_path / "saida").exists() and not (tmp_path / "analise").exists()

    # the reserve is not to be used: what the likely estimate leaves short is told
    computer["free"] = disk["peak_likely"] / GB + 9
    report, code = preflight_file(photos, given)
    short = report["disks"][0]
    assert code == 3 and not report["ok"] and report["verdict"] == "does_not_fit"
    assert short["missing_bytes"] == pytest.approx(GB, rel=0.01)
    assert preflight_file(photos, given | {"reserve_gb": 1})[1] == 0
    # only the worst case does not fit: it runs, and says so
    computer["free"] = disk["peak_likely"] / GB + 10.5
    report, code = preflight_file(photos, given)
    assert code == 0 and report["verdict"] == "tight"

    # memory: too little in the computer refuses; taken by other programs, only warns
    computer |= {"free": 100.0, "available": 1.0}
    assert preflight_file(photos, given)[0]["memory"]["verdict"] == "tight"
    computer["total"] = 2.0
    report, code = preflight_file(photos, given)
    assert code == 3 and report["memory"]["verdict"] == "does_not_fit"

    # it admits or refuses, and never offers a way to do less
    assert report["role"] == "admission"
    text = json.dumps(report)
    for word in ("gsd", "threshold", "sgv", "suggest", "downscale", "quality"):
        assert word not in text


def test_what_is_already_there_is_not_asked_again(
    photos: Path, tmp_path: Path, computer: dict[str, float]
) -> None:
    given = _all(tmp_path)

    def items() -> dict[str, Any]:
        return {i["id"]: i for d in preflight_file(photos, given)[0]["disks"] for i in d["items"]}

    before = items()
    _put(tmp_path / "saida/onde/mosaico/mosaico-relativo.json", "{}")
    _put(tmp_path / "saida/onde/posicoes.json", "{}")
    with _put(tmp_path / "analise/loftr/2336.npz").open("wb") as sparse:
        sparse.truncate(16_000_000_000)
    after = items()
    assert before["mosaic"]["likely_bytes"] > 0 == after["mosaic"]["high_bytes"]
    assert after["groups"]["likely_bytes"] == 0
    assert after["analysis"]["likely_bytes"] == 500_000_000
    assert after["analysis"]["have_bytes"] == 16_000_000_000
    assert after["delivery"] == before["delivery"]


def test_only_the_stages_that_will_run_and_the_photos_that_have_a_place_count(
    photos: Path, tmp_path: Path, computer: dict[str, float]
) -> None:
    rows = [{"name": n, "longitude": -55.0 + k * 2, "latitude": -20.0}
            for k, n in enumerate(NAMES[:2])]  # fmt: skip
    places = _put(tmp_path / "posicoes.json", {"photos": rows})
    _put(photos / "quebrada.tif", b"nada")
    _put(photos / "notas.txt", b"x")
    given = {"profile": BUDGET, "scenes": tmp_path / "s/cbers", "positions": places}
    report, code = preflight_file(photos, given)
    assert code == 0 and report["photos"] == 2 and report["units"]["scene"] == 2
    assert [i["id"] for i in report["disks"][0]["items"]] == ["scenes"]
    assert report["memory"]["steps"] == [] and report["unreadable"] == []
    report, _ = preflight_file(photos, {"profile": BUDGET, "cascade": tmp_path / "c"})
    assert report["photos"] == 3 and report["unreadable"] == ["quebrada.tif"]

    for wrong in (
        {"scenes": tmp_path / "s"},  # nothing says how much ground
        {},  # no stage
        {"cascade": tmp_path / "c", "reserve_gb": -1},
    ):
        report, code = preflight_file(photos, {"profile": BUDGET, **wrong})
        assert code == 1 and report["problems"]
    assert preflight_file(tmp_path / "nada", given)[1] == 1


def test_the_scenes_over_a_lot_and_the_peak_of_each_disk() -> None:
    near = [(-55.0 + k * 0.1, -20.0 - k * 0.1) for k in range(5)]
    assert scenes_over(near, 80) == 1
    assert scenes_over([*near, (-49.0, -17.0), (-49.1, -17.1)], 80) == 2
    assert scenes_over([(-55.0, -20.0), (-55.0, -21.5), (-54.99, -19.6)], 80) == 2


def test_the_estimate_holds_on_the_lot_it_did_not_come_from() -> None:
    profile = parse_budget_profile(_json(BUDGET))
    items = {i["id"]: i["bytes"] for i in profile["items"]}
    measured = _json(BENCHMARK)
    assert [lot["role"] for lot in measured["lots"]] == ["calibration", "check"]
    for lot in measured["lots"]:
        samples, real = lot["pixels"] * lot["bands"], lot["bytes"]
        assert items["delivery"][0] * samples == pytest.approx(real["delivery"], rel=0.03)
        assert items["delivery"][1] * samples >= real["delivery"]
        assert real["mosaic"] <= items["mosaic"][1] * lot["pixels"]
    for run in measured["lots"][0]["renders"].values():
        most = (items["delivery"][1] + items["attempts"][1]) / 1.52
        assert run["renders"] / run["photos"] <= most
    peaks = {m["step"].split(" ")[0]: m["peak_mib"] * 1024**2 for m in measured["memory"]}
    steps = {m["step"]: m["bytes"] for m in profile["memory"]}
    assert peaks["LoFTR"] <= steps["loftr"][1]
    assert peaks["georef-estimation-sweep"] <= steps["lightglue"][0]


def _lot(root: Path, delivered: tuple[str, ...], done: bool = True) -> Path:
    """The folder of a lot as the scripts leave it."""
    names = {"photos": [{"name": n} for n in NAMES]}
    _put(root / "onde/mosaico/mosaico-relativo.json", names)
    _put(root / "onde/mosaico/componente-1/mosaico.tif", b"m" * 100)
    _put(root / "onde/grupos/grupo-1/mosaico.tif", b"g" * 50)
    _put(root / "onde/posicoes.json", names | {"groups": [{"group": "grupo-1", "mi": "2336"}]})
    _put(root / "cbers/cenas/CBERS_1/CBERS_1_BAND0.tif", b"c" * 1000)
    _put(root / "alternativas/lote-1-1/referencias/tm.tif", b"r" * 30)
    run = root / "cascata"
    targets = [{"role": "target", "path": f"lote\\fotos\\{n}.tif"} for n in NAMES]
    _put(run / "rodada-0/manifesto.json", {"assets": targets})
    _put(run / "rodada-0/mascaras/foto_a/analysis-mask.tif", b"k" * 5)
    _put(run / "rodada-1/cenas/LT05/LT05_SR_B4.TIF", b"t" * 40)
    for name in NAMES:
        _put(run / f"entrega/rodada-0/{name}_georref_epsg_31982.tif", b"d" * 200)
        _put(run / f"entrega/rodada-0/{name}_georref.render.json", "{}")
    for name in delivered:
        other = run / f"entrega/final/{name}_georref_epsg_31982.tif"
        other.parent.mkdir(parents=True, exist_ok=True)
        os.link(run / f"entrega/rodada-0/{name}_georref_epsg_31982.tif", other)
        _put(run / f"entrega/final/{name}_georref_epsg_4674.tif", b"e" * 300)
        _put(run / f"entrega/final/{name}_georref.render.json", "{}")
        _put(run / f"entrega/final/pontos/{name}-v1.points", "x")
    if done:
        _put(run / "entrega/final/LEIA-ME.txt", "x")
    return root


def _inventory(root: Path, out: Path, **more: Any) -> dict[str, Any]:
    report, code = inventory_file(root, {"profile": CATALOGUE, "out": out, **more})
    assert code == 0, report
    made: dict[str, Any] = _json(out)
    _valid(made, "lot-inventory")
    return made


def test_persistence_classes_recomputability_lineage_retention_and_resume(tmp_path: Path) -> None:
    root = _lot(tmp_path / "lote", NAMES[:2])
    before = sorted(str(p) for p in root.rglob("*"))
    made = _inventory(root, tmp_path / "um.json")
    assert sorted(str(p) for p in root.rglob("*")) == before
    kinds = {k["id"]: k for k in made["kinds"]}
    # one photo has no file: what may still find it is needed, and the delivery always stays
    assert made["state"] == ["missing"] and made["missing_photos"] == ["foto_c"]
    needed = {k for k, v in kinds.items() if v["class"] == "needed"}
    assert needed == {"scenes", "other_scenes", "references", "masks"}
    assert kinds["scenes"]["needed_because"] == ["missing"]
    assert kinds["delivery"]["class"] == kinds["records"]["class"] == "authoritative"
    assert kinds["delivery"]["retention"] == "always" and kinds["delivery"]["redo"] is None
    # what can be made again says from what, how, and at what cost
    assert kinds["mosaic"]["class"] == "recomputable"
    assert kinds["mosaic"]["retention"] == "until_ordered"
    assert kinds["mosaic"]["redo"]["by"] == "relative-mosaic"
    assert kinds["references"]["made_from"] == ["scenes", "other_scenes"]
    assert kinds["scenes"]["redo"]["download_bytes"] == 1000
    assert "references" in kinds["scenes"]["feeds"]
    # the attempts that lost: two of the three pictures are also in the delivery
    attempts = kinds["attempt_images"]
    assert attempts["class"] == "disposable" and attempts["bytes"] == 600
    assert attempts["freed_bytes"] == 200
    bodies = {s.st_ino: s.st_size for s in (p.stat() for p in root.rglob("*") if p.is_file())}
    assert made["bytes"] == sum(bodies.values())

    # every photo delivered: nothing asks for the images any more
    whole = _inventory(_lot(tmp_path / "inteiro", NAMES), tmp_path / "dois.json")
    assert whole["state"] == [] and whole["classes"]["needed"]["files"] == 0
    # one that is still running (or stopped) keeps everything it may go on from
    running = _inventory(_lot(tmp_path / "meio", (), done=False), tmp_path / "tres.json")
    assert "cascading" in running["state"] and running["classes"]["disposable"]["bytes"] == 50
    assert {k["class"] for k in running["kinds"] if k["id"] == "attempt_images"} == {"needed"}


def test_the_inputs_that_are_gone_count_in_the_cost_and_a_stranger_is_never_offered(
    tmp_path: Path,
) -> None:
    root = _lot(tmp_path / "lote", NAMES)
    (root / "cbers/cenas/CBERS_1/CBERS_1_BAND0.tif").unlink()
    _put(root / "minhas-coisas/tese.docx", b"x" * 9)
    _put(root / "cascata/entrega/anotado.tif", b"x" * 9)
    _put(tmp_path / "analise/loftr-1/2336.npz", b"x" * 7)
    made = _inventory(root, tmp_path / "um.json", analysis=tmp_path / "analise")
    kinds = {k["id"]: k for k in made["kinds"]}
    assert kinds["references"]["redo"]["first"] == ["scenes"]
    assert kinds["analysis"]["bytes"] == 7 and kinds["analysis"]["class"] == "recomputable"
    strangers = {f["path"] for f in made["files"] if f["class"] == "unknown"}
    assert strangers == {"minhas-coisas/tese.docx", "cascata/entrega/anotado.tif"}

    given = {"profile": CATALOGUE, "out": tmp_path / "um.json"}
    assert inventory_file(root, given)[1] == 1  # never overwritten
    given["out"] = tmp_path / "x.json"
    assert inventory_file(tmp_path / "nada", given)[1] == 1
    assert inventory_file(root, given | {"analysis": root / "onde"})[1] == 1
    # one cascade alone, with any name
    alone = _inventory(root / "cascata", tmp_path / "so.json")
    assert {"delivery", "attempt_images", "masks"} <= {k["id"] for k in alone["kinds"]}


def test_the_profiles_fit_their_contracts_and_bad_ones_are_refused() -> None:
    budget, catalogue = _json(BUDGET), _json(CATALOGUE)
    _valid(budget, "budget-profile")
    _valid(catalogue, "persistence-catalogue")
    assert budget["reserve_gb"] == 10  # Owner, 2026-12-25 (D3)
    item = budget["items"][0]
    for wrong in (
        budget | {"items": [item | {"bytes": [2, 1]}]},
        budget | {"items": [item | {"per": "dia"}]},
        budget | {"items": [item | {"place": "lua"}]},
        budget | {"reserve_gb": -1},
        budget | {"scene_km": 0},
        budget | {"extra": 1},
        budget | {"schema_version": "9"},
        [],
    ):
        with pytest.raises(MosaicError):
            parse_budget_profile(wrong)
    kinds = parse_catalogue(catalogue)
    assert kind_of("entrega/georreferenciadas/a.tif", kinds) == kinds[0]
    assert kind_of("CASCATA-2/entrega/Final/a_georref_epsg_31983.tif", kinds) == kinds[1]
    for name in ("pontos/a.points", "a_georref_epsg_4674.tif"):
        assert kind_of(f"CASCATA-2/entrega/Final/{name}", kinds) == kinds[2]
    scenes = next(k for k in kinds if k["id"] == "scenes")
    for wrong in (
        scenes | {"class": "talvez"},
        scenes | {"needed_while": ["sempre"]},
        scenes | {"made_from": ["nada"]},
        scenes | {"redo": None},
        scenes | {"redo": scenes["redo"] | {"minutes_per_gb": -1}},
        scenes | {"class": "authoritative"},
        scenes | {"match": []},
    ):
        with pytest.raises(MosaicError):
            parse_catalogue(catalogue | {"kinds": [wrong]})
    with pytest.raises(MosaicError):
        parse_catalogue(catalogue | {"kinds": [*kinds, kinds[0]]})


def test_the_scripts_ask_before_they_start_and_stop_unless_told_otherwise() -> None:
    lots = ROOT / "infra/lots"
    script = (lots / "lote-cabe.ps1").read_text(encoding="utf-8")
    assert "if ($SeguirMesmoAssim)" in script and 'throw "o lote não cabe' in script
    first = {
        "lote-completo.ps1": "lote-nacional.ps1",
        "lote-nacional.ps1": 'Ops "relative-mosaic"',
        "lote-entrega.ps1": "ops lot-references",
        "lote-cascata.ps1": 'PSScriptRoot\\lote-operacional.ps1"',
    }
    for name, work in first.items():
        text = (lots / name).read_text(encoding="utf-8")
        body = text[text.index("$ErrorActionPreference") :]
        assert body.index("lote-cabe.ps1") < body.index(work), name
        for passed in ("-ReservaGB $ReservaGB", "-SeguirMesmoAssim:$SeguirMesmoAssim"):
            assert passed in body, name


def test_from_the_command_line(photos: Path, tmp_path: Path, computer: dict[str, float]) -> None:
    out = io.StringIO()
    argv = ["ops", "lot-preflight", str(photos), "--profile", str(BUDGET),
            "--cascade", str(tmp_path / "c")]  # fmt: skip
    assert cli.main(argv, {}, out, io.StringIO()) == 0
    assert json.loads(out.getvalue())["verdict"] == "fits"
    computer["free"] = 1
    assert cli.main(argv, {}, io.StringIO(), io.StringIO()) == 3
    root = _lot(tmp_path / "lote", NAMES)
    argv = ["ops", "lot-inventory", str(root), "--profile", str(CATALOGUE),
            "--out", str(tmp_path / "i.json")]  # fmt: skip
    assert cli.main(argv, {}, io.StringIO(), io.StringIO()) == 0


def test_the_memory_of_this_computer() -> None:
    total, available = fit.memory()
    assert 0 < available <= total
