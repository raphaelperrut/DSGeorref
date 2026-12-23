"""EPIC-111 Lote 3: the first interaction of a georeferencing project, with the camera and the
terrain model and its data (ADR-062, D3; the Owner's decisions E1 to E3)."""

import hashlib
import io
import json
import shutil
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.georeferencing.adapters.camera.command import camera_fit_file
from dsgeorref_geo.contexts.georeferencing.adapters.camera.setup import (
    no_terminal,
    project_setup_file,
    scale_of,
)
from dsgeorref_geo.contexts.georeferencing.domain import camera as cam
from dsgeorref_geo.contexts.georeferencing.domain.homography.errors import GeoreferencingError
from test_camera_fit import (
    ROOT,
    mirror,  # noqa: F401  (the synthetic terrain fixture)
    write_run,
)

CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/ortorretificacao"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def dem_folder(mirror: Path, tmp_path: Path) -> Path:  # noqa: F811
    """A fresh copy of the synthetic tiles, without index nor record."""
    folder = tmp_path / "mdt"
    folder.mkdir()
    shutil.copy(mirror.parent / "s14w048.tif", folder / "s14w048.tif")
    return folder


def scripted(answers: dict[str, str]) -> Any:
    asked: list[str] = []

    def ask(question: str, default: str | None) -> str:
        asked.append(question)
        for start, answer in sorted(answers.items(), key=lambda item: -len(item[0])):
            if question.startswith(start):
                return answer
        if default is None:
            raise AssertionError(f"pergunta sem resposta: {question}")
        return default

    ask.asked = asked  # type: ignore[attr-defined]
    return ask


def test_scale_factor_divides_or_multiplies() -> None:
    assert scale_of("/100") == pytest.approx(0.01) and scale_of("dividir por 100") == 0.01
    assert scale_of("÷10") == pytest.approx(0.1) and scale_of("*0.5") == 0.5
    assert scale_of("x2") == 2.0 and scale_of("0,01") == 0.01 and scale_of("multiplicar por 3") == 3
    for wrong in ("/0", "metade", "*-1", ""):
        with pytest.raises(GeoreferencingError, match="fator"):
            scale_of(wrong)


def test_ast10_with_fathomdem_on_the_first_interaction(dem_folder: Path, tmp_path: Path) -> None:
    """The user only says the name, AST-10, where the terrain model is and that it is
    FathomDEM: the camera profile is the KC-1B's, the model's data come filled in, the
    folder is indexed once, and the project leads camera-fit by itself."""
    ask = scripted({"Nome": "Folha MI 1991", "Projeto": "1", "Pasta": str(dem_folder), "MDT": "1"})
    report, code = project_setup_file(tmp_path / "projeto.json", {}, ask, ROOT)
    assert code == 0 and report["kind"] == "ast10"
    assert report["camera"] == {
        "profile_id": "ast10-kc1b",
        "mode": "fixed",
        "focal_px": 3600.0,
        "focal_bounds_px": [3600.0, 3600.0],
    }
    dem = report["dem"]
    assert (dem["provider_id"], dem["license"], dem["scale"]) == (
        "fathomdem",
        "CC-BY-NC-SA-4.0",
        0.01,
    )
    assert dem["vertical_datum"].startswith("EGM2008") and not dem["index_reused"]
    assert dem["tiles"] == 1 and "FathomDEM" in dem["attribution"]
    document = _load(tmp_path / "projeto.json")
    jsonschema.validate(document, _load(CONTRACT / "georef-project.schema.json"))
    project = cam.parse_georef_project(document)
    assert project.camera.focal_px == 3600 and project.ortho.min_relief_m == 150

    write_run(tmp_path / "run", dem_folder / "dsgeorref-mirror.json")
    summary, code = camera_fit_file(
        tmp_path / "run", None, None, None, project=tmp_path / "projeto.json"
    )
    assert code == 0 and summary["plausible"] == 1
    pose = _load(tmp_path / "run" / "sintetico-positivo.camera.json")
    assert pose["camera_profile"]["sha256"] == cam.canonical_sha256(document["camera"])

    again, _ = project_setup_file(tmp_path / "outra.json", {}, ask, ROOT)
    assert again["dem"]["index_reused"]  # same record: no second pass over the bytes
    index = dem_folder / "dsgeorref-mirror.json"
    before = _load(index)
    forced, _ = project_setup_file(tmp_path / "outra.json", {"reindex": True}, ask, ROOT)
    assert not forced["dem"]["index_reused"]
    after = _load(index)  # same tiles, same bytes; only the index's created_at may differ
    assert {k: v for k, v in after.items() if k != "created_at"} == {
        k: v for k, v in before.items() if k != "created_at"
    }
    assert forced["dem"]["mirror_sha256"] == hashlib.sha256(index.read_bytes()).hexdigest()
    index.write_text(index.read_text(encoding="utf-8") + "\n", encoding="utf-8")  # it changed
    summary, code = camera_fit_file(
        tmp_path / "run", None, None, None, project=tmp_path / "projeto.json"
    )
    assert code == 1 and "project-setup" in summary["problems"][0]  # the index changed


def test_another_collection_and_another_terrain_model(dem_folder: Path, tmp_path: Path) -> None:
    """A collection without camera data estimates the focal length between the bounds the
    user gives; another terrain model gets the licence, attribution, factor, nodata and
    datum the user gives, written next to its tiles."""
    ask = scripted(
        {
            "Nome": "Acervo Sul",
            "Projeto": "2",
            "Focal mínima": "2000",
            "Focal máxima": "6000",
            "Pasta": str(dem_folder),
            "MDT:": "2",
            "Nome do MDT": "ANADEM teste",
            "Licença": "CC-BY-4.0",
            "Link": "https://creativecommons.org/licenses/by/4.0/",
            "Texto de atribuição": "ANADEM (exemplo de teste)",
            "Fator": "dividir por 100",
            "Nodata": "-32768",
            "Datum": "EGM2008",
        }
    )
    report, code = project_setup_file(tmp_path / "sul.json", {}, ask, ROOT)
    assert code == 0 and report["kind"] == "other"
    assert report["camera"]["mode"] == "estimated" and report["camera"]["focal_bounds_px"] == [
        2000,
        6000,
    ]
    record = _load(dem_folder / "dsgeorref-dem.json")
    asset = record["asset_classes"][0]
    assert record["provider_id"] == "anadem-teste" and asset["class_id"] == "anadem-teste-elevation"
    assert asset["encoding"] == {
        "scale": 0.01,
        "offset": 0,
        "nodata": -32768.0,
        "unit": "m",
        "vertical_datum": "EGM2008",
    }
    assert asset["rights"]["attribution"] == "ANADEM (exemplo de teste)"
    assert asset["rights"]["commercial_use"] == "unknown" and not asset["rights"]["share_alike"]
    assert report["dem"]["license"] == "CC-BY-4.0"
    jsonschema.validate(
        _load(tmp_path / "sul.json"), _load(CONTRACT / "georef-project.schema.json")
    )


def test_without_a_terminal_a_missing_answer_stops(dem_folder: Path, tmp_path: Path) -> None:
    report, code = project_setup_file(tmp_path / "p.json", {"kind": "ast10"}, no_terminal, ROOT)
    assert code == 1 and "Nome do projeto" in report["problems"][0]
    given = {"name": "x", "kind": "ast10", "dem": str(tmp_path / "nao-existe")}
    assert (
        "inexistente"
        in project_setup_file(tmp_path / "p.json", given, no_terminal, ROOT)[0]["problems"][0]
    )
    wrong = {"name": "x", "kind": "ast-11", "dem": str(dem_folder)}
    assert project_setup_file(tmp_path / "p.json", wrong, no_terminal, ROOT)[1] == 1


def test_ops_project_setup_with_options(dem_folder: Path, tmp_path: Path) -> None:
    out = io.StringIO()
    args = ["ops", "project-setup", str(tmp_path / "p.json"), "--root", str(ROOT)]
    args += [
        "--name",
        "Folha",
        "--kind",
        "ast10",
        "--dem",
        str(dem_folder),
        "--dem-preset",
        "fathomdem",
    ]
    assert cli.main(args, env={}, out=out) == 0
    assert json.loads(out.getvalue())["dem"]["provider_id"] == "fathomdem"


def test_the_example_is_a_valid_project() -> None:
    example = _load(CONTRACT / "examples" / "georef-project.example.json")
    jsonschema.validate(example, _load(CONTRACT / "georef-project.schema.json"))
    assert cam.parse_georef_project(example).camera.focal_px == 3600


def test_a_broken_project_fails_closed(dem_folder: Path, tmp_path: Path) -> None:
    given = {"name": "Folha", "kind": "ast10", "dem": str(dem_folder), "dem_preset": "fathomdem"}
    project_setup_file(tmp_path / "p.json", given, no_terminal, ROOT)
    good = _load(tmp_path / "p.json")
    for change in (
        {"kind": "other"},  # an AST-10 camera in a project of another kind
        {"schema_version": "2.0.0"},
        {"name": " "},
        {"extra": 1},
    ):
        with pytest.raises(GeoreferencingError):
            cam.parse_georef_project(good | change)
