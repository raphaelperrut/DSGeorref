"""`ops lot-readme` (EPIC-101): the LEIA-ME.txt of a delivered lot, from its own reports."""

import io
import json
from pathlib import Path
from typing import Any

import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli

ROOT = Path(__file__).resolve().parents[4]
PACK = ROOT / "infra/ai/model-packs/loftr-outdoor-onnx-1.0.0.json"
DEM = {
    "provider_id": "fathomdem",
    "license": "CC-BY-NC-SA-4.0",
    "attribution": "FathomDEM v1.0, Uhe et al. (2025)",
}


def _write(path: Path, document: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return path


def _photo(final: Path, name: str, pair: str, verdict: str, ortho: bool) -> None:
    product = {"product": "orthophoto", "dem": DEM} if ortho else {"product": "homography"}
    outputs = [{"crs": "EPSG:31982"}, {"crs": "EPSG:4674"}]
    _write(final / f"{name}_georref.render.json", {"product": product, "outputs": outputs})
    _write(
        final / f"{name}_georref.sgv-verdict.json",
        {
            "candidate_id": pair,
            "verdict": verdict,
            "hard_gates": [{"name": "min_inliers", "value": 715}],
            "metrics": {
                "transfer_error_p50_m": {"value": 27.14},
                "transfer_error_p95_m": {"value": 54.89},
            },
        },
    )
    _write(
        final / f"{name}_georref.output-grid.json",
        {
            "delivery": {"geotransform": [-49.1, 2e-5, 0, -17.4, 0, -2e-5], "width": 6000,
                         "height": 6000},
            "resolution": {"pixel_size_m": 2.43},
        },
    )  # fmt: skip
    runner = {"libraries": {"opencv": "5.1.0", "gdal": "3.12.2"}}
    activity = {"ended_at": "2026-12-23T11:40:56Z", "runner": runner}
    _write(final / f"{name}_georref.provenance.json", {"activity": activity})


@pytest.fixture
def lot(tmp_path: Path) -> dict[str, Path]:
    """Two photos delivered of a lot of three: one accepted orthophoto, one reviewable."""
    cascade = tmp_path / "cascata"
    final = cascade / "entrega" / "final"
    _photo(final, "foto-a", "a-tm", "accepted", True)
    _photo(final, "foto-b", "b-tm", "reviewable", False)
    points = final / "pontos"
    points.mkdir()
    rows = "point_id,origin,state\n1,automatic,used\n2,automatic,discarded\n3,automatic,used\n"
    (points / "a-tm-v1.csv").write_text(rows, encoding="utf-8")
    photos = [{"pair_id": "a-tm", "attempt": "rodada-1-loftr", "mismatch_m": 28.8}]
    summary = {"median_m": 12.2, "worst_pair_m": 28.0}
    _write(cascade / "vizinhas-1.json", {"photos": [], "summary": {"median_m": 99.0}})
    _write(cascade / "vizinhas-2.json", {"photos": photos, "summary": summary})
    _write(cascade / "vizinhas-resumo-2.json", {"ok": True})
    camera = {"pair_id": "a-tm", "relief_m": 205.1, "median_px": 10.045}
    _write(cascade / "rodada-1/camera-loftr.json", {"pairs": [camera]})
    matcher = {"matcher_id": "loftr", "runtime_version": "1.32.0"}
    _write(cascade / "rodada-1/loftr/a-tm.json", {"matcher": matcher})
    rights = {"license": "public-domain", "access_basis": "USGS", "attribution": "Landsat, USGS"}
    source = {"source_id": "tm", "provider": "USGS, Landsat 5 TM", "rights": rights}
    targets = [
        {"asset_id": f"foto-{x}", "role": "target", "source_id": "f", "path": f"fotos/foto-{x}.tif"}
        for x in "abc"
    ]
    reference = {"asset_id": "cena", "role": "reference", "source_id": "tm",
                 "path": "refs/LT05_1984.tif", "acquired": "1984-08-14", "gsd_m": 30.0}  # fmt: skip
    pairs = [{"pair_id": f"{x}-tm", "reference_asset_id": "cena"} for x in "ab"]
    manifest = _write(
        tmp_path / "manifesto.json",
        {"sources": [source], "assets": [*targets, reference], "pairs": pairs},
    )
    return {"final": final, "cascade": cascade, "manifest": manifest}


def _run(lot: dict[str, Path], *more: str) -> tuple[dict[str, Any], int, str]:
    out = lot["final"] / "LEIA-ME.txt"
    args = ["ops", "lot-readme", str(lot["final"]), "--cascade", str(lot["cascade"]),
            "--manifest", str(lot["manifest"]), "--out", str(out), "--lot-id", "lote-teste",
            "--modelpack", str(PACK), *more]  # fmt: skip
    report = io.StringIO()
    code = cli.main(args, env={}, out=report)
    raw = out.read_bytes() if out.exists() else b""
    assert not raw or (raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw)  # opens in Notepad
    return json.loads(report.getvalue()), code, raw.decode("utf-8-sig").replace("\r\n", "\n")


def test_the_readme_says_what_the_reports_say(lot: dict[str, Path]) -> None:
    report, code, text = _run(lot)
    assert code == 0 and report["photos"] == 2 and report["missing"] == ["foto-c"]
    assert "GEORREFERENCIAMENTO - LOTE-TESTE" in text and "Processado em 23/12/2026" in text
    assert "aceitou 1 de 2. Confira antes de usar: foto-b." in " ".join(text.split())
    assert "Fotos do lote sem arquivo aqui: foto-c." in text
    row = next(x for x in text.split("\n") if x.startswith("foto-a") and "aceita" in x)
    assert row.split() == ["foto-a", "715", "2", "27", "55", "205", "10,0", "29", "aceita"]
    row = next(x for x in text.split("\n") if x.startswith("foto-b") and "revisável" in x)
    assert row.split() == ["foto-b", "715", "-", "27", "55", "-", "-", "-", "revisável"]
    assert "LT05_1984: USGS, Landsat 5 TM; 1984-08-14; 30 m; fotos: 2." in text
    assert "mediana de 12 m; o pior par tem 28 m" in text  # the last check, not the first
    assert "- OpenCV 5.1.0: Apache-2.0." in text and "- ONNX Runtime 1.32.0: MIT." in text
    assert "loftr-outdoor-onnx 1.0.0: Apache-2.0." in " ".join(text.split())
    # nobody told the custody: it is said, never made up
    assert "custódia: não informado" in text
    assert report["not_informed"] == ["credito", "custodia", "datas", "licenca"]
    assert "nenhuma acurácia absoluta é declarada" in " ".join(text.split())
    assert max(len(x) for x in text.split("\n") if "https://" not in x) <= 100


def test_the_licence_of_the_terrain_reaches_the_orthophotos(lot: dict[str, Path]) -> None:
    _, _, text = _run(lot)
    flat = " ".join(text.split())
    assert "ATENÇÃO: as ortofotos usam FathomDEM v1.0, com licença CC-BY-NC-SA-4.0" in flat
    assert "não permite uso comercial" in flat
    # without any orthophoto there is no terrain model, and no warning
    render = lot["final"] / "foto-a_georref.render.json"
    document = json.loads(render.read_text(encoding="utf-8"))
    _write(render, {**document, "product": {"product": "homography"}})
    _, _, text = _run(lot)
    assert "ATENÇÃO" not in text and "FathomDEM" not in text


def test_what_only_the_operator_knows_comes_from_info(lot: dict[str, Path]) -> None:
    told = {
        "titulo": "Piracanjuba-GO",
        "custodia": "DSG, via LAI",
        "credito": "USAF, 1964",
        "licenca": "sem termo formal",
        "datas": {"foto-a": "29/07/1964"},
        "observacoes": ["O norte das fotos está girado."],
    }
    info = _write(lot["cascade"] / "info.json", told)
    report, code, text = _run(lot, "--info", str(info))
    assert code == 0 and report["not_informed"] == []
    assert "GEORREFERENCIAMENTO - PIRACANJUBA-GO" in text and "DSG, via LAI" in text
    assert "29/07/1964" in text and "- O norte das fotos está girado." in text
    _write(info, {"autor": "x"})  # a key it does not know is a mistake, not silence
    assert _run(lot, "--info", str(info))[1] == 1


def test_an_empty_delivery_is_unusable(lot: dict[str, Path], tmp_path: Path) -> None:
    empty = tmp_path / "vazia"
    empty.mkdir()
    report, code, _ = _run({**lot, "final": empty})
    assert code == 1 and "nenhuma foto" in report["problems"][0]
