"""Giving the disk back from a lot: a preview, and then exactly that (EPIC-103 Lote 2, ADR-077 D4,
REQ-RMQ-004)."""

import io
import json
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.relative_mosaic.adapters.cleaning_command import clean_file
from test_lot_budget import CATALOGUE, CONTRACT, NAMES, ROOT, _json, _lot, _put

GB = 1024**3


def _aged(root: Path) -> Path:
    """The lot as it is an hour after it ended."""
    before = time.time() - 3600
    for path in root.rglob("*"):
        if path.is_file():
            os.utime(path, (before, before))
    return root


@pytest.fixture
def lot(tmp_path: Path) -> Iterator[Path]:
    yield _aged(_lot(tmp_path / "lote", NAMES))


def _there(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def _preview(root: Path, out: Path, **more: Any) -> tuple[dict[str, Any], int]:
    report, code = clean_file(root, {"profile": CATALOGUE, "preview": out, **more})
    if code != 1:
        jsonschema.validate(_json(out), _json(CONTRACT / "lot-cleanup.schema.json"))
    return report, code


def _accept(root: Path, seen: Path, out: Path, **more: Any) -> tuple[dict[str, Any], int]:
    return clean_file(root, {"profile": CATALOGUE, "accept": seen, "out": out, **more})


def _kinds(report: dict[str, Any]) -> list[str]:
    return [k["id"] for k in report["kinds"]]


def test_quota_pinning_dependency_aware_eviction_dry_run_and_recompute_plan(
    lot: Path, tmp_path: Path
) -> None:
    before = _there(lot)
    # the dry run: only what is disposable, and nothing leaves
    report, code = _preview(lot, tmp_path / "um.json")
    assert code == 0 and _there(lot) == before
    assert _kinds(report) == ["group_mosaics", "attempt_images", "technical_images"]
    # the ones in metres and the attempts are the same files; the delivery is in EPSG:4674
    assert report["files"] == 7 and report["freed_bytes"] == 650

    # what can be made again leaves by order, the dearest last; the plan has the inputs first
    report, code = _preview(lot, tmp_path / "dois.json", recomputable=True)
    assert _kinds(report)[-2:] == ["other_scenes", "scenes"]
    assert {"delivery", "records"}.isdisjoint(_kinds(report))
    plan = [s["kind"] for s in report["redo"]]
    assert plan.index("scenes") < plan.index("references") < plan.index("attempt_images")
    assert plan.index("mosaic") < plan.index("group_mosaics")
    downloads = {s["kind"]: s["download_bytes"] for s in report["redo"]}
    assert downloads["scenes"] == 1000 and downloads["references"] == 0

    # a quota: from the cheapest, and no more than it takes
    report, code = _preview(lot, tmp_path / "tres.json", recomputable=True, free_gb=60 / GB)
    assert code == 0 and _kinds(report) == ["group_mosaics", "mosaic"]
    assert report["short_bytes"] == 0 and report["freed_bytes"] == 150
    report, code = _preview(lot, tmp_path / "quatro.json", recomputable=True, free_gb=1)
    assert code == 3 and report["short_bytes"] == GB - report["freed_bytes"]

    # pinned: it stays, and the plan does not ask for it
    keep = ["CBERS/cenas/CBERS_1/**", "onde/**"]
    report, _ = _preview(lot, tmp_path / "cinco.json", recomputable=True, keep=keep)
    assert {"scenes", "mosaic", "group_mosaics"}.isdisjoint(_kinds(report))
    assert "scenes" not in {s["kind"] for s in report["redo"]}

    # one written as Windows does also keeps; one that misses is refused, not ignored
    report, _ = _preview(lot, tmp_path / "seis.json", recomputable=True, keep=["cbers\\**"])
    assert "scenes" not in _kinds(report)
    report, code = _preview(lot, tmp_path / "sete.json", recomputable=True, keep=["cebrs/**"])
    assert code == 1 and "não casa" in report["problems"][0]

    # accepted: exactly those leave, the delivery is whole, and it is written down
    seen = _json(tmp_path / "tres.json")
    record = tmp_path / "registro.json"
    report, code = _accept(lot, tmp_path / "tres.json", record)
    assert code == 0 and report["removed"] == 2
    assert before - _there(lot) == {f["path"] for f in seen["files"]}
    done = _json(record)
    jsonschema.validate(done, _json(CONTRACT / "lot-cleanup.schema.json"))
    assert done["status"] == "done" and done["files"] == seen["files"] and not done["failed"]


def test_what_is_authoritative_needed_or_unknown_never_leaves(tmp_path: Path) -> None:
    root = _aged(_lot(tmp_path / "lote", NAMES[:2]))  # one photo still without a file
    _put(root / "minhas-coisas/tese.docx", b"x")
    report, _ = _preview(root, tmp_path / "um.json", recomputable=True)
    listed = {f["path"] for f in _json(tmp_path / "um.json")["files"]}
    assert _kinds(report) == ["group_mosaics", "attempt_images", "technical_images", "mosaic"]
    assert not any("4674" in p or "minhas" in p or "cenas" in p for p in listed)
    for name in ("delivery", "records", "scenes", "unknown", "nada"):
        report, code = _preview(root, tmp_path / f"{name}.json", kind=[name])
        assert code == 1 and not (tmp_path / f"{name}.json").exists(), name
    # a kind there is none of is not an error: there is nothing to remove
    assert _preview(root, tmp_path / "x.json", kind=["late_images"])[1] == 3
    # a forged preview does not make it possible either
    forged = _json(tmp_path / "um.json")
    held = root / "cascata/entrega/final/foto_a_georref.render.json"
    forged["files"] = [{"path": "cascata/entrega/final/foto_a_georref.render.json",
                        "kind": "delivery", "bytes": held.stat().st_size,
                        "changed_ns": held.stat().st_mtime_ns}]  # fmt: skip
    seen = _put(tmp_path / "forjada.json", forged)
    report, code = _accept(root, seen, tmp_path / "r.json", idle_min=0)
    assert code == 1 and "não pode sair" in report["problems"][0] and held.exists()


def test_the_last_copy_of_a_delivered_photo_stays(lot: Path, tmp_path: Path) -> None:
    final = lot / "cascata/entrega/final"
    (final / "foto_b_georref_epsg_4674.tif").unlink()
    report, _ = _preview(lot, tmp_path / "zero.json")
    assert report["only_copies_kept"] == ["cascata/entrega/final/foto_b_georref_epsg_31982.tif"]
    (final / "foto_b_georref_epsg_31982.tif").unlink()
    report, _ = _preview(lot, tmp_path / "um.json")
    last = "cascata/entrega/rodada-0/foto_b_georref_epsg_31982.tif"
    assert report["only_copies_kept"] == [last]
    assert last not in {f["path"] for f in _json(tmp_path / "um.json")["files"]}


def test_nothing_leaves_when_something_changed_or_the_lot_may_be_running(
    lot: Path, tmp_path: Path
) -> None:
    seen, out = tmp_path / "um.json", tmp_path / "r.json"
    _preview(lot, seen, recomputable=True)
    whole = _there(lot)

    def refused(why: str, **more: Any) -> None:
        report, code = _accept(lot, seen, out, **more)
        assert code == 1 and why in report["problems"][0], report
        assert not out.exists() and _there(lot) == whole

    mosaic = lot / "onde/mosaico/componente-1/mosaico.tif"
    old = mosaic.stat()
    os.utime(mosaic)
    refused("pode estar rodando")
    refused("mudou desde a prévia", idle_min=0)
    os.utime(mosaic, ns=(old.st_atime_ns, old.st_mtime_ns))
    # a photo lost its file: the images are needed again
    render = lot / "cascata/entrega/final/foto_c_georref.render.json"
    render.rename(tmp_path / "guardado")
    whole = _there(lot)
    refused("mudou desde a prévia")
    (tmp_path / "guardado").rename(render)
    whole = _there(lot)
    other = _json(seen)
    seen = _put(tmp_path / "outra.json", other | {"folder": "/outra"})
    refused("outra pasta")
    seen = _put(tmp_path / "feita.json", other | {"status": "done"})
    refused("espera uma prévia")
    seen = tmp_path / "um.json"
    assert _accept(lot, seen, out)[1] == 0
    assert _accept(lot, seen, out)[1] == 1  # the record is never overwritten
    assert _accept(lot, seen, tmp_path / "r2.json")[1] == 1  # nor done twice


def test_one_file_that_does_not_go_is_told_and_the_others_go(
    lot: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _preview(lot, tmp_path / "um.json", recomputable=True)
    real = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name == "tm.tif":
            raise PermissionError("aberto no QGIS")
        real(self, missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    report, code = _accept(lot, tmp_path / "um.json", tmp_path / "r.json")
    path = "alternativas/lote-1-1/referencias/tm.tif"
    assert code == 3 and report["failed"] == [{"path": path, "why": "PermissionError"}]
    assert (lot / path).exists() and report["removed"] == report["files"] - 1


def test_a_cascade_alone_and_the_analysis_in_another_folder(lot: Path, tmp_path: Path) -> None:
    analysis = tmp_path / "analise"
    _put(analysis / "loftr-1/2336.npz", b"x" * 7)
    _aged(analysis)
    seen = tmp_path / "um.json"
    given = {"analysis": analysis, "kind": ["analysis"]}
    assert _preview(lot, seen, **given)[0]["freed_bytes"] == 7
    assert _accept(lot, seen, tmp_path / "r.json")[1] == 0 and not _there(analysis)
    late = lot / "cascata/entrega/passada-1/foto_a_georref_epsg_31982.tif"
    _put(late, b"p" * 20)
    seen = tmp_path / "dois.json"
    report, _ = _preview(lot / "cascata", seen, kind=["late_images"])
    assert report["files"] == 1 and report["freed_bytes"] == 20
    assert _accept(lot / "cascata", seen, tmp_path / "r2.json", idle_min=0)[1] == 0
    assert not late.exists() and late.parent.exists()


def test_from_the_command_line_and_in_the_scripts(lot: Path, tmp_path: Path) -> None:
    base = ["ops", "lot-clean", str(lot), "--profile", str(CATALOGUE)]
    seen, out = tmp_path / "um.json", io.StringIO()
    argv = [*base, "--preview", str(seen), "--recomputable", "--kind", "mosaic", "--free-gb", "1"]
    assert cli.main(argv, {}, out, io.StringIO()) == 3  # the quota is not reached
    assert json.loads(out.getvalue())["kinds"][0]["id"] == "mosaic"
    argv = [*base, "--accept", str(seen), "--out", str(tmp_path / "r.json")]
    assert cli.main(argv, {}, io.StringIO(), io.StringIO()) == 0

    lots = ROOT / "infra/lots"
    texts = {p.name: p.read_text(encoding="utf-8") for p in lots.glob("*.ps1")}
    cascade, late = texts["lote-cascata.ps1"], texts["lote-completar.ps1"]
    kept = cascade.index("if (-not $ManterTentativas)")
    assert cascade.index("-SemLimpeza") < kept < cascade.index('lote-limpar.ps1" -Lote $Saida')
    assert late.index('"lot-readme"') < late.index("lote-limpar.ps1")
    # at the end of a lot nobody ordered anything: only the disposable
    script = texts["lote-limpar.ps1"]
    assert "if ($Automatica -and ($Refaziveis -or $LiberarGB -gt 0)) { throw" in script
    assert script.index("if (Rodando) { throw") < script.index("    Apagar @()\n")
