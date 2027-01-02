"""EPIC-038 Lote 1 (ADR-094): the heat map of a lot in its reports and in what is delivered."""

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from dsgeorref.contexts.result_reporting.domain.lot import heat
from test_lot_packages import _inside, _run
from test_lot_packages import delivery as delivery
from test_lot_readme import ROOT, _write
from test_lot_readme import _run as _readme
from test_lot_readme import lot as lot


def _measured(final: Path, name: str, **changes: Any) -> dict[str, Any]:
    """A photo of 2 x 2 cells, one out of it and one without a point near."""
    render = final / f"{name}_georref.render.json"
    document = {
        "schema_version": "1.0.0", "photo": name,
        "profile": {"profile_id": "p", "sha256": "0" * 64},
        "render_sha256": hashlib.sha256(render.read_bytes()).hexdigest(),
        "candidate_sha256": "0" * 64, "measured_on": "orthophoto",
        "breaks": {"precision_m": [20, 40], "stretch_pct": [-2, 2]},
        "summary": {"pixel_m": 2.4, "stretch_min_pct": -6.5, "stretch_max_pct": 3.0,
                    "scale_ratio": 1.1, "precision_p50_m": 25.0, "precision_p95_m": 50.0,
                    "precision_worst_cell_m": 61.6, "points": 9, "cells": 3,
                    "cells_without_measure": 1},
        "flags": [],
        "grid": {"crs": "EPSG:4674", "extent": [-49.1, -17.5, -49.0, -17.4], "columns": 2,
                 "rows": 2, "inside": "1110", "precision_m": [10.0, 61.6, None, None],
                 "stretch_pct": [-6.5, 0.0, 3.0, None]},
        "outline": None, "points": [[-49.05, -17.45, 25.0]],
    } | changes  # fmt: skip
    _write(final / f"{name}_georref.deformation.json", document)
    return document


def _facts(html: str) -> dict[str, Any]:
    found = re.search(r'id="facts">(.*?)</script>', html, re.S)
    assert found
    return dict(json.loads(found.group(1)))


def test_the_delivery_has_the_map_and_the_table_its_numbers(delivery: dict[str, Path]) -> None:
    final = delivery["final"]
    assert _run(delivery)[1] == 0  # nothing was measured: no map, and the lot is delivered
    whole = delivery["out"] / "lote-teste-entrega"
    assert not (whole / heat.NAME).exists()
    flags = [{"measure": "side_ratio", "value": 1.2, "limit": 1.08}]
    _measured(final, "foto-a", flags=flags)
    assert _run(delivery)[1] == 0  # an old lot gets it when the folder is made again
    html = (whole / heat.NAME).read_text(encoding="utf-8")
    assert "{{" not in html and "http" not in html  # one file, which asks nobody for anything
    told = _facts(html)
    (photo,) = told["photos"]
    assert photo["warped"] == ["lados"] and photo["precision_m"] == [10.0, 61.6, None, None]
    assert photo["verdict"] == "aceita" and told["unmeasured"] == ["foto-b"]
    assert _inside(delivery, "resumo")[heat.NAME].decode("utf-8") == html
    assert (whole / "relatorios/foto-a_georref.deformation.json").is_file()
    lines = (whole / "fotos.csv").read_text(encoding="utf-8-sig").splitlines()
    table = [dict(zip(lines[0].split(";"), row.split(";"), strict=True)) for row in lines[1:3]]
    keys = ("Maior deformação (%)", "Pior trecho (m)", "Sem medida (%)", "Aviso de deformação")
    assert [table[0][k] for k in keys] == ["-6,5", "61,6", "33,3", "sim"]
    assert [table[1][k] for k in keys] == ["", "", "", ""]


def test_a_measure_of_another_geotiff_or_broken_says_nothing(lot: dict[str, Path]) -> None:
    final = lot["final"]
    page = final / "resultados.html"

    def shown() -> Any:
        assert _readme(lot, "--page", str(page))[1] == 0
        return _facts(page.read_text(encoding="utf-8"))["photos"][0]["worst_m"]

    _measured(final, "foto-a")
    assert shown() == 61.6
    for wrong in ({"render_sha256": "0" * 64}, {"schema_version": "9"}, {"grid": {}}):
        _measured(final, "foto-a", **wrong)
        assert shown() is None


def test_a_refused_photo_is_not_in_the_map(delivery: dict[str, Path]) -> None:
    for name in ("foto-a", "foto-b"):
        _measured(delivery["final"], name)
    decided = {"decision": "refused", "by": "Ana Lima", "at": "2026-12-27T15:00:00-03:00"}
    review = _write(
        delivery["cascade"] / "revisao.json",
        {"schema_version": "1.0.0", "last": 7, "photos": {"foto-b": decided}},
    )
    report, code = _run(delivery, "--review", str(review), "--package", "entrega")
    assert code == 0, report
    html = (delivery["out"] / "lote-teste-entrega" / heat.NAME).read_text(encoding="utf-8")
    assert [p["name"] for p in _facts(html)["photos"]] == ["foto-a"] and "foto-b" not in html


def test_every_lot_is_measured_before_its_reports_and_never_stopped_by_it(tmp_path: Path) -> None:
    lots = ROOT / "infra/lots"
    late = (lots / "lote-completar.ps1").read_text(encoding="utf-8")
    call = 'lote-calor.ps1" -Cascata $Cascata'
    assert late.index(call) < late.index('Ops "lot-readme"')
    out = (lots / "lote-exportar.ps1").read_text(encoding="utf-8")
    assert out.index(call) < out.index("ops lot-package")
    if (shell := shutil.which("pwsh")) is None:
        pytest.skip("sem PowerShell")
    script = str(lots / "lote-calor.ps1")
    done = subprocess.run(  # there is no Python of the system here: it says so, and goes on
        [shell, "-NoProfile", "-File", script, "-Cascata", str(tmp_path)],
        cwd=tmp_path, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    assert done.returncode == 0 and "sem o mapa de calor" in done.stdout, done.stderr
