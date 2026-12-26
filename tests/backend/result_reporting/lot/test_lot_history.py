"""Every report of a lot is kept, and the delivery shows the current one (EPIC-102 Lote 1,
ADR-078, REQ-RMR-001)."""

import hashlib
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.result_reporting.adapters.lot.mosaic import mosaic as read_mosaic
from test_lot_readme import ROOT, _photo, _run, _write
from test_lot_readme import lot as lot

CONTRACT = ROOT / "contracts/contexts/result_reporting/geo/resultados-do-lote"


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _report(lot: dict[str, Path], *more: str) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """What the command says, the LEIA-ME and the facts of the page."""
    page = lot["final"] / "resultados.html"
    kept = lot["cascade"] / "relatorios"
    said, code, text = _run(lot, "--page", str(page), "--history", str(kept), *more)
    assert code == 0, said
    raw = page.read_text(encoding="utf-8").split('id="facts">')[1].split("</script>")[0]
    return said, " ".join(text.split()), json.loads(raw)


def _tree(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(folder.rglob("*")) if p.is_file()}  # fmt: skip


def _mosaic(folder: Path) -> tuple[Path, Path]:
    """a-b strong, c tied only to b, and d alone; judged with the part as one group whole."""
    edges = [{"a": "foto-a", "b": "foto-b", "inliers": 900, "residual_px": 2.0},
             {"a": "foto-b", "b": "foto-c", "inliers": 60, "residual_px": 7.5}]  # fmt: skip
    quality = {"edges": edges, "residual_median_px": 4.75, "residual_max_px": 7.5}
    photos = ["foto-a", "foto-b", "foto-c"]
    part = {"id": "componente-1", "photos": photos, "quality": quality}
    left = [{"photo": "foto-d", "reason": "sem sobreposição"}]
    _write(folder / "mosaico/mosaico-relativo.json", {"mosaics": [part], "left_out": left})
    group = {"mosaics": [part | {"id": "grupo-1", "photos": photos[::-1]}]}
    raw = _write(folder / "grupos/mosaico-relativo.json", group).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    judged = {"id": "grupo-1", "photos": 3, "verdict": "reviewable",
              "articulation_photos": ["foto-b"]}  # fmt: skip
    verdict = {"mosaic_sha256": sha, "mosaics": [judged]}
    return folder / "mosaico", _write(folder / "veredito.json", verdict)


def test_relative_mosaic_report_snapshots_current_view_and_history(
    lot: dict[str, Path], tmp_path: Path
) -> None:
    folder, verdict = _mosaic(tmp_path / "onde")
    more = ("--mosaic", str(folder), "--mosaic-verdict", str(verdict))
    kept = lot["cascade"] / "relatorios"
    said, text, facts = _report(lot, *more)
    assert said["report"] == {"number": 1, "new": True, "problems": []}
    first = _json(kept / "relatorio-1/relatorio.json")
    jsonschema.validate(first, _json(CONTRACT / "lot-report.schema.json"))
    assert first["previous"] is None and first["changes"]["entered"] == ["foto-a", "foto-b"]
    assert [s["name"] for s in first["sources"]["mosaic"]] == [
        "mosaico-relativo.json", "veredito.json"
    ]  # fmt: skip
    assert first["sources"]["neighbours"][0]["name"] == "vizinhas-2.json"
    # the mosaic, in both files
    part = facts["mosaic"]["parts"][0]
    assert part["verdict"] == "reviewable" and part["holding"] == ["foto-b"]
    assert part["single"] == ["foto-a", "foto-c"] and facts["mosaic"]["alone"] == ["foto-d"]
    assert facts["mosaic"]["links"][1] == ["foto-b", "foto-c", 60]
    assert "1 parte, com 3 fotos. Verificador: revisável." in text
    assert "Sem sobreposição com nenhuma (1): foto-d." in text
    # a verdict on other groups says nothing of these
    groups = folder.parent / "grupos/mosaico-relativo.json"
    raw = groups.read_bytes()
    groups.write_bytes(raw + b" ")
    shown, problems = read_mosaic(folder, verdict)
    assert shown and shown["parts"][0]["verdict"] is None and not problems
    groups.write_bytes(raw)
    # what is delivered is what was kept
    before = _tree(kept)
    for name in ("LEIA-ME.txt", "resultados.html"):
        assert (lot["final"] / name).read_bytes() == before[f"relatorio-1/{name}"]

    # the same again is not another report
    said, _, facts = _report(lot, *more)
    assert said["report"] == {"number": 1, "new": False, "problems": []}
    assert _tree(kept) == before and len(facts["history"]) == 1

    # a photo enters, one gets another verdict: a second report, and the first is untouched
    _photo(lot["final"], "foto-c", "a-tm", "accepted", False)
    _photo(lot["final"], "foto-b", "b-tm", "accepted", False)
    said, text, facts = _report(lot, *more)
    assert said["report"]["number"] == 2 and said["report"]["new"]
    after = _tree(kept)
    assert {k: v for k, v in after.items() if k.startswith("relatorio-1/")} == before
    second = _json(kept / "relatorio-2/relatorio.json")
    jsonschema.validate(second, _json(CONTRACT / "lot-report.schema.json"))
    sha = hashlib.sha256(before["relatorio-1/relatorio.json"]).hexdigest()
    assert second["previous"] == {"number": 1, "sha256": sha}
    assert second["changes"] == {
        "entered": ["foto-c"], "left": [], "changed": [{"name": "foto-b", "what": ["verdict"]}]
    }  # fmt: skip
    # the current view tells the whole history
    assert [(r["number"], r["photos"], r["accepted"]) for r in facts["history"]] == [
        (1, 2, 1), (2, 3, 3)
    ]  # fmt: skip
    assert "Relatório 2 do lote" in text and "1 foto entrou, 1 mudou." in text


def test_an_altered_report_is_told_and_the_delivery_goes_on(lot: dict[str, Path]) -> None:
    kept = lot["cascade"] / "relatorios"
    _report(lot)
    (kept / "relatorio-1/LEIA-ME.txt").write_text("outra coisa", encoding="utf-8")
    said, _, _ = _report(lot)
    assert said["report"]["problems"] == ["relatorio-1/LEIA-ME.txt foi alterado ou sumiu"]
    assert (kept / "relatorio-1/LEIA-ME.txt").read_text(encoding="utf-8") == "outra coisa"
    # one that cannot be read keeps its number
    (kept / "relatorio-1/relatorio.json").write_text("{", encoding="utf-8")
    said, _, facts = _report(lot)
    assert said["report"]["number"] == 2 and "ilegível" in said["report"]["problems"][0]
    assert [r["number"] for r in facts["history"]] == [2]
    # what a run that stopped left behind is not a report
    (kept / ".relatorio-3").mkdir()
    _photo(lot["final"], "foto-c", "a-tm", "accepted", False)
    assert _report(lot)[0]["report"]["number"] == 3


def test_the_report_of_an_older_delivery_is_kept_before_it_is_written_over(
    lot: dict[str, Path],
) -> None:
    _run(lot)  # as before this version
    old = (lot["final"] / "LEIA-ME.txt").read_bytes()
    _, _, facts = _report(lot)
    kept = lot["cascade"] / "relatorios"
    assert (kept / "anterior/LEIA-ME.txt").read_bytes() == old
    assert [p.name for p in (kept / "anterior").iterdir()] == ["LEIA-ME.txt"]
    assert len(facts["history"]) == 1


def test_an_image_made_again_is_a_change(lot: dict[str, Path]) -> None:
    file = lot["final"] / "foto-a_georref.render.json"
    document = _json(file)
    for sha in ("1" * 64, "2" * 64):
        document["outputs"][0]["file"] = {"name": "x.tif", "sha256": sha}
        _write(file, document)
        _report(lot)
    second = _json(lot["cascade"] / "relatorios/relatorio-2/relatorio.json")
    assert second["changes"]["changed"] == [{"name": "foto-a", "what": ["images"]}]


def test_what_cannot_be_read_or_kept_never_costs_the_lot_its_report(lot: dict[str, Path]) -> None:
    where = _write(lot["cascade"] / "m/mosaico-relativo.json", {"mosaics": [{"id": "x"}]})
    said, _, facts = _report(lot, "--mosaic", str(where.parent))
    assert facts["mosaic"] is None and "sem o mosaico no relatório" in said["problems"][0]
    assert said["report"]["number"] == 1
    # a file where the folder of the reports should be
    file = lot["cascade"] / "ocupado"
    file.write_text("x", encoding="utf-8")
    page = lot["final"] / "resultados.html"
    said, code, text = _run(lot, "--page", str(page), "--history", str(file))
    assert code == 0 and said["report"]["number"] is None and "GEORREFERENCIAMENTO" in text
    assert "relatório não guardado" in said["report"]["problems"][0]


@pytest.mark.parametrize("missing", ["mosaico", "historico"])
def test_without_a_mosaic_or_a_history_nothing_is_said(lot: dict[str, Path], missing: str) -> None:
    more = ("--mosaic", str(lot["cascade"] / "nada")) if missing == "mosaico" else ()
    page = lot["final"] / "resultados.html"
    said, code, text = _run(lot, "--page", str(page), *more)
    assert code == 0 and said["report"] is None
    assert "Mosaico das fotos" not in text and "Relatório 1" not in text


def test_the_script_keeps_the_reports_beside_the_delivery() -> None:
    script = (ROOT / "infra/lots/lote-completar.ps1").read_text(encoding="utf-8")
    assert '@("--history", "$Cascata\\relatorios")' in script
    assert '@("--mosaic", $Mosaico)' in script and '"--mosaic-verdict", $VeredMosaico' in script
