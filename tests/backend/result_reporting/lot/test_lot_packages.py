"""The packages of a lot, ready to be sent (EPIC-102 Lote 2, ADR-078 D4, REQ-RMR-003)."""

import hashlib
import io
import json
import os
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref.contexts.result_reporting.adapters.lot import package, packaging
from dsgeorref.contexts.result_reporting.domain.lot.packages import folder_name, parse_profile
from rasterio.transform import from_origin
from test_lot_history import _report
from test_lot_readme import ROOT, _write
from test_lot_readme import lot as lot

CONTRACT = ROOT / "contracts/contexts/result_reporting/geo/resultados-do-lote"
PROFILE = ROOT / "infra/export-profiles/pacotes-0.3.0.json"
GRIDS = (("31982", (600_000, 8_000_000), 2.0), ("4674", (-49, -17), 2e-5))
IDS = ["entrega", "resumo", "tecnico", "visualizacao", "reproducao"]


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _tif(path: Path, crs: str, corner: tuple[float, float], pixel: float) -> str:
    """Half photo, half nothing; its SHA-256."""
    pixels = np.full((3, 400, 600), 90, np.uint8)
    mask = np.zeros((400, 600), np.uint8)
    mask[:, :300] = 255
    with (
        rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True),
        rasterio.open(path, "w", driver="GTiff", width=600, height=400, count=3, dtype="uint8",
                      crs=crs, transform=from_origin(*corner, pixel, pixel)) as out,
    ):  # fmt: skip
        out.write(pixels)
        out.write_mask(mask)
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def delivery(lot: dict[str, Path]) -> dict[str, Path]:
    """The lot of the LEIA-ME with its GeoTIFFs, and its report."""
    final = lot["final"]
    for name in ("foto-a", "foto-b"):
        outputs = []
        for crs, corner, pixel in (
            ("31982", (600_000, 8_000_000), 2.0),
            ("4674", (-49, -17), 2e-5),
        ):
            file = f"{name}_georref_epsg_{crs}.tif"
            sha = _tif(final / file, f"EPSG:{crs}", corner, pixel)
            other = file.replace(".tif", ".validity.tif")
            shutil.copy(final / file, final / other)
            outputs.append({"crs": f"EPSG:{crs}", "file": {"name": file, "sha256": sha},
                            "validity": {"name": other, "sha256": sha}})  # fmt: skip
        render = final / f"{name}_georref.render.json"
        _write(render, _json(render) | {"outputs": outputs})
    manifest = _json(lot["manifest"])
    for asset in manifest["assets"]:
        asset["sha256"] = hashlib.sha256(asset["path"].encode()).hexdigest()
    _write(lot["manifest"], manifest)
    (lot["cascade"] / "mosaico/componente-1").mkdir(parents=True)
    (lot["cascade"] / "mosaico/componente-1/previa.jpg").write_bytes(b"jpg")
    _report(lot)
    return lot | {"out": lot["cascade"] / "pacotes"}


def _run(lot: dict[str, Path], *more: str) -> tuple[dict[str, Any], int]:
    argv = ["ops", "lot-package", str(lot["final"]), "--cascade", str(lot["cascade"]),
            "--manifest", str(lot["manifest"]), "--profile", str(PROFILE), "--out",
            str(lot["out"]), "--lot-id", "lote-teste", "--mosaic",
            str(lot["cascade"] / "mosaico"), "--used", str(PROFILE), "--revision", "abc",
            *more]  # fmt: skip
    said = io.StringIO()
    code = cli.main(argv, env={}, out=said)
    return json.loads(said.getvalue()), code


def _inside(lot: dict[str, Path], name: str) -> dict[str, bytes]:
    top = f"lote-teste-{name}"
    with zipfile.ZipFile(lot["out"] / f"{top}.zip") as archive:
        assert archive.testzip() is None
        return {n.removeprefix(f"{top}/"): archive.read(n) for n in archive.namelist()}


def _status(said: dict[str, Any]) -> dict[str, str]:
    return {p["id"]: p["status"] for p in said["packages"]}


def test_layered_summary_technical_visual_reproducibility_export_profiles(
    delivery: dict[str, Path],
) -> None:
    final = delivery["final"]
    before = {p: p.read_bytes() for p in final.rglob("*") if p.is_file()}
    said, code = _run(delivery)
    assert code == 0 and _status(said) == dict.fromkeys(IDS, "made"), said
    assert {p: p.read_bytes() for p in final.rglob("*") if p.is_file()} == before
    assert sorted(p.name for p in delivery["out"].iterdir()) == sorted(
        ["lote-teste-entrega", *(f"lote-teste-{i}.zip" for i in IDS[1:])]
    )

    # the delivery: whole, with every GeoTIFF, which are not on the disk twice
    whole = delivery["out"] / "lote-teste-entrega"
    images = sorted(final.glob("*_4674*.tif"))
    assert len(images) == 4 and said["linked"]
    for image in images:
        assert os.path.samefile(whole / "georreferenciadas" / image.name, image)
    assert not list(whole.rglob("*31982*"))  # the ones in metres are of the work
    assert not os.path.samefile(whole / "LEIA-ME.txt", final / "LEIA-ME.txt")
    names = {p.relative_to(whole).as_posix() for p in whole.rglob("*") if p.is_file()}
    assert {"LEIA-ME.txt", "resultados.html", "LICENCAS.txt", "fotos.csv", "fotos.json",
            "fotos.geojson", "sem-georreferencia/foto-c.json", "contorno.geojson",
            "georreferenciadas/MI_2337_lote-teste.pdf",
            "pontos/a-tm-v1.csv", "relatorios/foto-a_georref.render.json"} <= names  # fmt: skip

    # the parts, each with only its own
    summary, technical = _inside(delivery, "resumo"), _inside(delivery, "tecnico")
    assert set(summary) == {"LEIA-ME.txt", "resultados.html", "LICENCAS.txt", "pacote.json"}
    assert "pontos/a-tm-v1.csv" in technical and "resultados.html" not in technical
    table = technical["fotos.csv"].decode("utf-8-sig").splitlines()
    row = table[1].split(";")
    assert row[:3] == ["foto-a", "georreferenciada",
                       "georreferenciadas/foto-a_georref_epsg_4674.tif"]  # fmt: skip
    assert ";".join(row[8:]).startswith("aceita;sim;-17,46;-49,04;2,43;715;2;27,14;54,89;205,1;")
    shape = json.loads(technical["fotos.geojson"])["features"][0]
    assert shape["geometry"]["coordinates"][0][0] == pytest.approx([-49.1, -17.52])
    drawn = _inside(delivery, "visualizacao")
    assert drawn["mosaico/componente-1.jpg"] == b"jpg"
    assert {"fotos/foto-a.jpg", "fotos/foto-a.wld", "fotos/foto-b.jpg"} <= set(drawn)
    again = _inside(delivery, "reproducao")
    assert again["perfis/pacotes-0.3.0.json"] == PROFILE.read_bytes()
    kept = delivery["manifest"].parent.name
    assert {"historico/relatorio-1/relatorio.json", f"manifestos/{kept}.json",
            "relatorios/foto-b_georref.provenance.json"} <= set(again)  # fmt: skip
    assert not [
        n for part in (summary, technical, drawn, again) for n in part if n.endswith(".tif")
    ]

    # each says what it holds, where it came from, and what is not in it
    report = delivery["cascade"] / "relatorios/relatorio-1/relatorio.json"
    documents = [json.loads(p["pacote.json"]) for p in (summary, technical, drawn, again)]
    for document in [_json(whole / "pacote.json"), *documents]:
        jsonschema.validate(document, _json(CONTRACT / "lot-package.schema.json"))
        sha = hashlib.sha256(report.read_bytes()).hexdigest()
        assert document["report"] == {"number": 1, "sha256": sha} and document["revision"] == "abc"
        out = {x["name"]: x for x in document["left_out"]}
        assert set(out) == {"foto-a.tif", "foto-b.tif", "LT05_1984.tif"}
        assert out["foto-a.tif"]["license"] == "não informado"  # said, never left out
        assert out["LT05_1984.tif"]["license"] == "public-domain"
        assert document["not_told"] == ["credito", "custodia", "licenca"]
    listed = {f["name"]: f["sha256"] for f in _json(whole / "pacote.json")["files"]}
    assert set(listed) == names - {"pacote.json"}
    assert all(hashlib.sha256((whole / n).read_bytes()).hexdigest() == s for n, s in listed.items())
    terms = " ".join(summary["LICENCAS.txt"].decode("utf-8-sig").split())
    assert "CC-BY-NC-SA-4.0" in terms and "não permite uso comercial" in terms
    assert "Licença: não informado" in terms


def test_the_previews_open_in_their_place(delivery: dict[str, Path], tmp_path: Path) -> None:
    _run(delivery, "--package", "visualizacao")
    with zipfile.ZipFile(delivery["out"] / "lote-teste-visualizacao.zip") as archive:
        archive.extractall(tmp_path / "z")
    file = tmp_path / "z/lote-teste-visualizacao/fotos/foto-a.jpg"
    with rasterio.open(file) as src:
        assert src.crs.to_epsg() == 31982 and (src.width, src.height) == (600, 400)
        assert src.bounds.left == pytest.approx(600_000) and src.res[0] == pytest.approx(2.0)
        pixels = src.read(1)
    assert abs(int(pixels[200, 100]) - 90) < 5 and pixels[200, 500] > 250  # white outside


def test_the_same_lot_is_not_packed_twice_and_a_new_report_takes_its_place(
    delivery: dict[str, Path],
) -> None:
    _run(delivery)
    first = {p.name: p.stat().st_mtime_ns for p in delivery["out"].iterdir()}
    said, code = _run(delivery)
    assert code == 0 and set(_status(said).values()) == {"unchanged"}
    assert {p.name: p.stat().st_mtime_ns for p in delivery["out"].iterdir()} == first
    # one that lost a file is made again, alone
    (delivery["out"] / "lote-teste-entrega/fotos.csv").unlink()
    assert _status(_run(delivery)[0])["entrega"] == "made"
    info = _write(delivery["cascade"] / "i.json", {"licenca": "CC-BY-4.0"})
    _report(delivery, "--info", str(info))
    said, _ = _run(delivery, "--info", str(info))
    assert set(_status(said).values()) == {"made"} and said["not_told"] == ["credito", "custodia"]
    document = json.loads(_inside(delivery, "resumo")["pacote.json"])
    assert document["report"]["number"] == 2
    assert {x["license"] for x in document["left_out"]} == {"CC-BY-4.0", "public-domain"}
    assert not list(delivery["out"].glob(".*"))


def test_on_another_disk_the_images_are_copied_and_compared(
    delivery: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(*_: Any) -> None:
        raise OSError("outro disco")

    monkeypatch.setattr(packaging.os, "link", refused)
    said, code = _run(delivery, "--package", "entrega")
    image = delivery["final"] / "foto-a_georref_epsg_4674.tif"
    copied = delivery["out"] / "lote-teste-entrega/georreferenciadas" / image.name
    assert code == 0 and not said["linked"] and not os.path.samefile(copied, image)
    assert copied.read_bytes() == image.read_bytes()
    # an image that is not the one its report tells of: nothing goes out, what there was stays
    raw = bytearray(image.read_bytes())
    raw[-1] ^= 1
    image.write_bytes(raw)
    (delivery["out"] / "lote-teste-entrega/fotos.csv").unlink()
    said, code = _run(delivery, "--package", "entrega")
    assert code == 3 and "não é o que o relatório dele diz" in said["packages"][0]["why"]
    assert copied.is_file() and not list(delivery["out"].glob(".*"))


def test_only_the_room_on_the_disk_limits_and_a_ceiling_is_for_who_asks(
    delivery: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    free = package.rules.GB * 10 + 1000
    usage = SimpleNamespace(disk_usage=lambda _: SimpleNamespace(free=free))
    monkeypatch.setattr(package, "shutil", usage)
    said, code = _run(delivery)
    assert code == 3 and set(_status(said).values()) == {"no_room"}
    assert "GB no disco" in said["packages"][0]["why"] and not list(delivery["out"].iterdir())
    assert _run(delivery, "--reserve-gb", "9")[1] == 0
    shutil.rmtree(delivery["out"])
    said, code = _run(delivery, "--reserve-gb", "9", "--max-mb", "0.02")
    assert code == 3 and _status(said)["entrega"] == "too_big"
    assert not (delivery["out"] / "lote-teste-entrega").exists()
    assert "size" not in _json(PROFILE) and "max" not in json.dumps(_json(PROFILE))


def test_a_delivery_without_an_image_or_an_unknown_package_is_refused(
    delivery: dict[str, Path],
) -> None:
    said, code = _run(delivery, "--package", "tudo")
    assert code == 1 and "pacote que não existe" in said["problems"][0]
    (delivery["final"] / "foto-b_georref_epsg_4674.tif").unlink()
    said, code = _run(delivery)
    assert code == 1 and "GeoTIFF que não está na entrega" in said["problems"][0]


def test_the_profile_fits_its_contract_and_always_has_the_images() -> None:
    profile = _json(PROFILE)
    jsonschema.validate(profile, _json(CONTRACT / "export-profile.schema.json"))
    rows = profile["packages"]
    assert [r["id"] for r in rows] == IDS and rows[0]["form"] == "folder"
    for wrong in (
        profile | {"packages": rows[1:]},  # nobody has the GeoTIFFs (Owner, 2026-12-25, D2)
        profile | {"packages": [*rows, rows[0]]},
        profile | {"packages": [rows[0] | {"form": "rar"}]},
        profile | {"packages": [rows[0] | {"parts": ["images", "segredo"]}]},
        profile | {"reserve_gb": -1},
        profile | {"max_mb": 500},
        profile | {"schema_version": "9"},
        [],
    ):
        with pytest.raises(ValueError):
            parse_profile(wrong)
    assert folder_name("Lote nº 1 / Goiás", "resumo") == "Lote-n-1-Goi-s-resumo"


def test_every_lot_ends_with_its_packages() -> None:
    lots = ROOT / "infra/lots"
    late = (lots / "lote-completar.ps1").read_text(encoding="utf-8")
    call = 'lote-exportar.ps1" -Cascata $Cascata -Automatica'
    assert late.index('Ops "lot-readme"') < late.index(call)
    script = (lots / "lote-exportar.ps1").read_text(encoding="utf-8")
    assert "try { Exportar } catch" in script  # one that fails does not cost the lot
    for line in script.splitlines():
        for path in line.split('"')[1::2]:
            if path.startswith("infra\\") and path.endswith(".json"):
                assert (ROOT / path.replace("\\", "/")).is_file(), path


def test_a_delivery_goes_out_without_the_label_that_could_not_be_drawn(
    delivery: dict[str, Path],
) -> None:
    for mask in delivery["final"].glob("*.validity.tif"):
        with rasterio.open(mask, "r+") as out:
            out.transform = from_origin(-30, -17, 2e-5, 2e-5)  # in the ocean, in no sheet
    said, code = _run(delivery, "--package", "entrega", "--title", "Campo Grande Lote 1")
    assert code == 0 and _status(said) == {"entrega": "made"}
    assert [w for w in said["without_preview"] if w.startswith("etiqueta: ")]
    whole = delivery["out"] / "lote-teste-entrega"
    assert not list(whole.rglob("*.pdf")) and not (whole / "contorno.geojson").exists()


def test_the_label_is_called_by_the_name_people_know(delivery: dict[str, Path]) -> None:
    assert _run(delivery, "--package", "entrega", "--title", "Campo Grande Lote 1")[1] == 0
    label = "lote-teste-entrega/georreferenciadas/MI_2337_Campo_Grande_Lote_1.pdf"
    assert (delivery["out"] / label).read_bytes().startswith(b"%PDF-")


def test_immutable_artifact_read_adapters_lineage_preserving_rematerialization_and_supersession(
    delivery: dict[str, Path],
) -> None:
    """REQ-SCM-003: what was delivered does not change; one made again is another, which says
    the one it replaces, and one of a version that does not open here is not replaced."""
    schema = _json(CONTRACT / "lot-package.schema.json")
    whole = delivery["out"] / "lote-teste-entrega"
    final = {p: p.read_bytes() for p in delivery["final"].rglob("*") if p.is_file()}
    assert _run(delivery)[1] == 0
    old = _json(whole / "pacote.json")
    assert old["previous"] is None and not (whole / "historico").exists()
    # as the SPRINT-009 left it: 1.1.0, with nothing about a previous one
    old = {k: v for k, v in old.items() if k != "previous"} | {"schema_version": "1.1.0"}
    jsonschema.validate(old, schema)
    _write(whole / "pacote.json", old)
    chain = [(whole / "pacote.json").read_bytes()]
    assert _status(_run(delivery)[0])["entrega"] == "unchanged"  # read, and left as it is
    assert (whole / "pacote.json").read_bytes() == chain[0]

    for number, licence in ((1, "CC-BY-4.0"), (2, "CC0-1.0")):
        info = _write(delivery["cascade"] / "i.json", {"licenca": licence})
        _report(delivery, "--info", str(info))
        assert _run(delivery, "--info", str(info))[1] == 0
        now = _json(whole / "pacote.json")
        jsonschema.validate(now, schema)
        file = f"historico/entregas/pacote-{number:03d}.json"
        before = json.loads(chain[-1])
        assert now["previous"] == {"created_at": before["created_at"], "file": file,
                                   "sha256": hashlib.sha256(chain[-1]).hexdigest()}  # fmt: skip
        kept = [p.read_bytes() for p in sorted((whole / "historico/entregas").iterdir())]
        assert kept == chain and {"1.2.0"} == {now["schema_version"]}
        assert file in {f["name"] for f in now["files"]}
        zipped = _inside(delivery, "resumo")
        said = json.loads(zipped["pacote.json"])["previous"]
        assert hashlib.sha256(zipped[said["file"]]).hexdigest() == said["sha256"]
        assert set(_status(_run(delivery, "--info", str(info))[0]).values()) == {"unchanged"}
        chain.append((whole / "pacote.json").read_bytes())
    assert {p: p.read_bytes() for p in final} == final | {
        p: p.read_bytes() for p in final if p.suffix == ".txt" or p.suffix == ".html"
    }

    # made by a later version, or by one of another kind: it stays as it is
    for version in ("1.99.0", "2.0.0"):
        _write(whole / "pacote.json", json.loads(chain[-1]) | {"schema_version": version})
        there = {p: p.read_bytes() for p in whole.rglob("*") if p.is_file()}
        (whole / "fotos.csv").unlink()
        said, code = _run(delivery, "--info", str(info), "--package", "entrega")
        assert code == 3 and "não substitui" in said["packages"][0]["why"]
        now_there = {p: p.read_bytes() for p in whole.rglob("*") if p.is_file()}
        assert now_there == {p: b for p, b in there.items() if p.name != "fotos.csv"}
        (whole / "fotos.csv").write_bytes(there[whole / "fotos.csv"])
