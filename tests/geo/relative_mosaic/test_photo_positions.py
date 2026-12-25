"""The position of each photo from the national triage (EPIC-112 Lote 3, ADR-074)."""

import io
import json
import re
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.relative_mosaic.adapters.placing_command import place_file

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = (
    ROOT / "contracts/contexts/relative_mosaic/geo/mosaico-relativo/photo-positions.schema.json"
)
SHA = "b" * 64


def _candidate(mi: str, loftr: int, light: int) -> dict[str, Any]:
    corners = [[-49.2, -17.0], [-49.0, -17.0], [-49.0, -17.4], [-49.2, -17.4]]
    return {
        "mi": mi,
        "inom": f"SE-{mi}",
        "inliers": loftr + light,
        "inliers_by_matcher": {"loftr": loftr, "disk-lightglue": light},
        "footprint": corners,
    }


def _write(folder: Path, candidates: list[Any], **change: Any) -> tuple[Path, Path]:
    triage, mosaic = folder / "triagem", folder / "mosaico"
    triage.mkdir(parents=True)
    mosaic.mkdir()
    document = {
        "profile": "p",
        "complete": True,
        "mosaic": {"sha256": SHA},
        "candidates": candidates,
    }
    (triage / "triagem.json").write_text(json.dumps(document | change), encoding="utf-8")
    moved = [[1, 0, 100], [0, 1, 300], [0, 0, 1]]
    photos = [{"name": n, "width": 200, "height": 200} for n in ("a", "b", "fora")]
    component = {"id": "componente-1", "raster_sha256": SHA, "width": 400, "height": 800}
    component["to_mosaic"] = {"a": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "b": moved}
    text = json.dumps({"photos": photos, "mosaics": [component]})
    (mosaic / "mosaico-relativo.json").write_text(text, encoding="utf-8")
    return triage, mosaic


def test_a_sheet_that_stands_out_places_the_photos(tmp_path: Path) -> None:
    triage, mosaic = _write(tmp_path, [_candidate("1", 27, 417), _candidate("2", 14, 0)])
    out = tmp_path / "posicoes.json"
    args = ["ops", "relative-mosaic-place", str(triage), "--mosaic", str(mosaic), "--out", str(out)]
    report = io.StringIO()
    assert cli.main(args, env={}, out=report) == 3  # one photo is out of the mosaic
    assert json.loads(report.getvalue())["without_position"] == ["fora"]
    document = json.loads(out.read_text(encoding="utf-8"))
    jsonschema.validate(document, json.loads(SCHEMA.read_text(encoding="utf-8")))
    where = {p["name"]: (p["longitude"], p["latitude"]) for p in document["photos"]}
    assert where["a"] == pytest.approx((-49.15, -17.05))
    assert where["b"] == pytest.approx((-49.10, -17.20))
    assert document["chosen_by"] == "lead" and document["sheet"]["mi"] == "1"
    assert place_file(triage, {"mosaic": mosaic, "out": out})[1] == 1  # never overwritten


@pytest.mark.parametrize(
    ("candidates", "change", "why"),
    [
        ([], {}, "nenhuma folha"),
        ([_candidate("1", 40, 0), _candidate("2", 5, 0)], {}, "não foi confirmada"),
        ([_candidate("1", 14, 14), _candidate("2", 14, 0)], {}, "2.0 vezes"),
        ([_candidate("1", 27, 417)], {"complete": False}, "não terminou"),
    ],
)
def test_without_a_clear_sheet_the_operator_decides(
    tmp_path: Path, candidates: list[Any], change: dict[str, Any], why: str
) -> None:
    triage, mosaic = _write(tmp_path, candidates, **change)
    options = {"mosaic": mosaic, "out": tmp_path / "posicoes.json"}
    report, code = place_file(triage, options)
    assert code == 3 and why in report["problems"][0] and not options["out"].exists()
    if candidates:
        report, code = place_file(triage, {**options, "candidate": "1"})
        document = json.loads(options["out"].read_text(encoding="utf-8"))
        assert code == 3 and document["chosen_by"] == "operator"
    assert place_file(triage, {**options, "out": tmp_path / "y", "candidate": "9"})[1] == 1


def test_the_triage_of_another_mosaic_is_refused(tmp_path: Path) -> None:
    triage, mosaic = _write(tmp_path, [_candidate("1", 27, 417)], mosaic={"sha256": "c" * 64})
    report, code = place_file(triage, {"mosaic": mosaic, "out": tmp_path / "x"})
    assert code == 1 and "outro mosaico" in report["problems"][0]


def test_the_lot_scripts_go_from_the_triage_to_the_cascade() -> None:
    national = (ROOT / "infra/lots/lote-nacional.ps1").read_text(encoding="utf-8")
    order = [national.index(f'Ops "{c}"') for c in
             ("relative-mosaic", "relative-mosaic-groups", "relative-mosaic-verify",
              "relative-mosaic-locate", "reference-triage")]  # fmt: skip
    assert order == sorted(order) and '"--features", $Analise' in national
    # the script only does what the system says comes next
    assert ".next" in national and '"--near", $proxima.near' in national
    # around a place already found, more turns and also between the sheets (ADR-075 D18)
    assert national.index("$PerfilEmVolta)") < national.index("$PerfilTriagem)")
    cascade = (ROOT / "infra/lots/lote-cascata.ps1").read_text(encoding="utf-8")
    # where each photo falls and how it lies go to the manifest, and scenes come unasked
    assert "-Posicoes $Posicoes" in cascade and "aquisicao-automatica-0.1.0.json" in cascade
    first = (ROOT / "infra/lots/lote-operacional.ps1").read_text(encoding="utf-8")
    assert '@("--positions", $Posicoes)' in first
    # the readme is written before anything is cleaned
    assert cascade.index('lote-completar.ps1" -Cascata') < cascade.index(
        "if (-not $ManterTentativas)"
    )
    flat = (ROOT / "infra/lots/lote-completar.ps1").read_text(encoding="utf-8")
    # the flat ones first, then the passes with the photos beside as the reference (D17)
    steps = ('"$($t.nome)-plana", $t.manifesto', 'Ops "lot-neighbours"', 'Ops "georef-run"')
    steps += ('Ops "georef-verify"', 'Entrar "passada-$k"', 'Ops "lot-readme"')
    at = 0
    for step in steps:
        at = flat.index(step, at)
    assert flat.count('"--flat-reviewable"') == 2
    assert flat.count("Confirmar $Propostas") == 1 and 'Ops "neighbour-confirm"' in flat


def test_one_script_takes_the_lot_from_the_photos_to_the_delivery() -> None:
    folder = ROOT / "infra/lots"
    texts = {p.name: p.read_text(encoding="utf-8") for p in folder.glob("*.ps1")}
    whole, delivery = texts["lote-completo.ps1"], texts["lote-entrega.ps1"]
    steps = [whole.index(f'& "$PSScriptRoot\\{n}.ps1"') for n in ("lote-nacional", "lote-entrega")]
    assert steps == sorted(steps)
    steps = [delivery.index(x) for x in ("ops relative-mosaic-locate", "ops lot-references",
                                         '& "$PSScriptRoot\\lote-cascata.ps1"')]  # fmt: skip
    assert steps == sorted(steps)
    for name, text in texts.items():
        # every profile, policy and catalogue a script names is in the repository
        for word in re.findall(r'"(infra\\[^"$]+\.json)"', text):
            assert (ROOT / word.replace("\\", "/")).is_file(), (name, word)
        # a parameter a script passes to another exists there
        for called, given in re.findall(r'& "\$PSScriptRoot\\([\w-]+\.ps1)"((?:.*`\n)*.*)', text):
            params = set(re.findall(r"\](?:\$(\w+))", texts[called].split("$ErrorAction")[0]))
            assert set(re.findall(r" -(\w+)", given)) <= params, (name, called)
