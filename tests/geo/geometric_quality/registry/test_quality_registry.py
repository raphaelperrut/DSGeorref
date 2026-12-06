"""EPIC-025 Lote 2: the QualityProfile registry — hash-chained log, lifecycle, commands."""

import copy
import io
import json
import shutil
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.geometric_quality.adapters.profiles import commands as c
from dsgeorref_geo.contexts.geometric_quality.domain import registry as reg
from dsgeorref_geo.contexts.geometric_quality.domain import sgv

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
OFFICIAL_DIR = ROOT / "infra/quality-profiles/official"
CONTRACTS = ROOT / "contracts/contexts/geometric_quality/geo"
SCHEMA = json.loads(
    (CONTRACTS / "quality-profile-registry/registry.schema.json").read_text(encoding="utf-8")
)
EXAMPLE_PATH = CONTRACTS / "strong-geometric-verifier/examples/sgv-profile.example.json"
EXAMPLE = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
BASE = sgv.parse_sgv_profile(EXAMPLE)
DAY = "2026-12-06"
CALIBRATION = {
    "corpus_id": "ast10-mi1991",
    "corpus_digest": "8fca2cb9da7182deea78796dbf383b91ae419daa77efd4636a5e173b3053894e",
    "split": "development",
    "report_sha256": "c" * 64,
}


def _log(folder: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((folder / "registry.json").read_text(encoding="utf-8"))
    jsonschema.validate(document, SCHEMA)
    return document


def _save(folder: Path, name: str, document: dict[str, Any]) -> Path:
    path = folder.parent / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def calibrated(version: str, parent: sgv.SgvProfile) -> dict[str, Any]:
    document = copy.deepcopy(EXAMPLE)
    document.update(profile_version=version, provisional=False, calibration=CALIBRATION)
    document["lineage"].update(
        parent={
            "profile_id": parent.profile_id,
            "profile_version": parent.profile_version,
            "sha256": parent.sha256,
        },
        justification=f"versão {version} calibrada",
    )
    return document


def clone_of(parent: sgv.SgvProfile) -> dict[str, Any]:
    document = copy.deepcopy(EXAMPLE)
    document["profile_id"] = "sgv-aerofoto-historica-rigido"
    document["lineage"] = {
        "origin": "custom",
        "parent": {
            "profile_id": parent.profile_id,
            "profile_version": parent.profile_version,
            "sha256": parent.sha256,
        },
        "author": "operador",
        "created": DAY,
        "justification": "aceite mais conservador",
    }
    return document


@pytest.fixture
def official(tmp_path: Path) -> Path:
    folder = tmp_path / "oficial"
    assert c.init_file(folder, "official", "teste-oficial")[1] == 0
    assert c.register_file(folder, EXAMPLE_PATH, "owner", "primeira versão", DAY)[1] == 0
    return folder


def promote(folder: Path, profile: sgv.SgvProfile, report: str) -> None:
    """The domain transition (the promote command comes in Lote 4)."""
    event = {
        "at": DAY,
        "event": "promoted",
        "profile": {
            "profile_id": profile.profile_id,
            "profile_version": profile.profile_version,
            "sha256": profile.sha256,
        },
        "path": None,
        "by": "owner",
        "reason": "calibrado e aprovado no gate",
        "evidence": {"calibration_report_sha256": report, "gate_decision_sha256": "d" * 64},
    }
    (folder / "registry.json").write_text(
        json.dumps(reg.append(_log(folder), event)), encoding="utf-8"
    )


def states(folder: Path) -> dict[str, str]:
    report, _ = c.list_file(folder)
    return {f"{r['profile_id']}@{r['profile_version']}": r["state"] for r in report["profiles"]}


def test_the_project_registry_replays_clean() -> None:
    report, code = c.list_file(OFFICIAL_DIR)
    assert code == 0 and report["problems"] == [] and report["kind"] == "official"
    _log(OFFICIAL_DIR)
    row = report["profiles"][0]
    assert (row["profile_id"], row["state"], row["sha256"]) == (
        "sgv-aerofoto-historica",
        "candidate",
        BASE.sha256,
    )
    assert row["provisional"] and not row["calibrated"]


@pytest.mark.parametrize("change", ["reason", "remove", "reorder"])
def test_any_edit_of_the_past_breaks_the_chain(official: Path, change: str) -> None:
    c.retire_file(official, "sgv-aerofoto-historica@0.1.0", "owner", "teste", DAY)
    document = _log(official)
    if change == "reason":
        document["events"][0]["reason"] = "outro motivo"
    elif change == "remove":
        document["events"].pop(0)
    else:
        document["events"].reverse()
    with pytest.raises(sgv.SgvError):
        reg.parse_registry(document)
    (official / "registry.json").write_text(json.dumps(document), encoding="utf-8")
    assert c.list_file(official)[1] == 1  # a broken log is unusable


def test_lifecycle_candidate_official_superseded_retired(official: Path) -> None:
    second = calibrated("0.2.0", BASE)
    assert c.register_file(official, _save(official, "v2.json", second), "owner", "v2", DAY)[1] == 0
    v2 = sgv.parse_sgv_profile(second)
    promote(official, v2, CALIBRATION["report_sha256"])
    assert states(official) == {
        "sgv-aerofoto-historica@0.1.0": "candidate",
        "sgv-aerofoto-historica@0.2.0": "official",
    }
    third = calibrated("0.3.0", v2)
    c.register_file(official, _save(official, "v3.json", third), "owner", "v3", DAY)
    promote(official, sgv.parse_sgv_profile(third), CALIBRATION["report_sha256"])
    assert states(official)["sgv-aerofoto-historica@0.2.0"] == "retired"  # superseded
    assert states(official)["sgv-aerofoto-historica@0.3.0"] == "official"
    assert c.retire_file(official, "sgv-aerofoto-historica@0.1.0", "owner", "fim", DAY)[1] == 0
    report, code = c.show_file(official, "sgv-aerofoto-historica@0.1.0")
    assert (
        code == 0
        and report["state"] == "retired"
        and [h["event"] for h in report["history"]] == ["registered", "retired"]
    )
    assert c.retire_file(official, "sgv-aerofoto-historica@0.1.0", "owner", "de novo", DAY)[1] == 3


@pytest.mark.parametrize("case", ["provisional", "wrong_report"])
def test_promotion_needs_a_calibrated_profile_and_its_report(official: Path, case: str) -> None:
    if case == "provisional":
        promote(official, BASE, CALIBRATION["report_sha256"])
    else:
        second = calibrated("0.2.0", BASE)
        c.register_file(official, _save(official, "v2.json", second), "owner", "v2", DAY)
        promote(official, sgv.parse_sgv_profile(second), "e" * 64)
    report, code = c.list_file(official)
    assert code == 3 and "official" not in {r["state"] for r in report["profiles"]}


@pytest.mark.parametrize("case", ["duplicate", "custom_in_official", "unknown_parent"])
def test_refused_registrations_write_nothing(official: Path, case: str) -> None:
    before = (official / "registry.json").read_text(encoding="utf-8")
    if case == "duplicate":
        path = EXAMPLE_PATH
    elif case == "custom_in_official":
        path = _save(official, "clone.json", clone_of(BASE))
    else:
        orphan = calibrated("0.2.0", BASE)
        orphan["lineage"]["parent"]["sha256"] = "f" * 64
        path = _save(official, "orfao.json", orphan)
    assert c.register_file(official, path, "owner", "teste", DAY)[1] == 3
    assert (official / "registry.json").read_text(encoding="utf-8") == before
    assert len(list((official / "profiles").glob("*.json"))) == 1


@pytest.mark.parametrize("case", ["edited_document", "stray_file"])
def test_a_tampered_folder_is_reported(official: Path, case: str) -> None:
    target = official / "profiles/sgv-aerofoto-historica@0.1.0.json"
    if case == "edited_document":
        document = json.loads(target.read_text(encoding="utf-8"))
        document["hard_limits"]["min_inliers"] = 4
        target.write_text(json.dumps(document), encoding="utf-8")
    else:
        shutil.copyfile(target, official / "profiles/sgv-aerofoto-historica@9.9.9.json")
    report, code = c.list_file(official)
    assert code == 3 and report["problems"]


def test_a_custom_registry_holds_active_clones_only(tmp_path: Path) -> None:
    folder = tmp_path / "custom"
    c.init_file(folder, "custom", "instancia")
    clone = _save(folder, "clone.json", clone_of(BASE))
    assert c.register_file(folder, clone, "operador", "projeto X", DAY)[1] == 1  # needs --official
    assert c.register_file(folder, clone, "operador", "projeto X", DAY, OFFICIAL_DIR)[1] == 0
    report, _ = c.list_file(folder, OFFICIAL_DIR)
    rows = [(r["state"], r["parent_state"]) for r in report["profiles"]]
    assert rows == [("active", "candidate")]
    official_here = c.register_file(folder, EXAMPLE_PATH, "operador", "não", DAY, OFFICIAL_DIR)
    assert official_here[1] == 3
    document = _log(folder)
    with pytest.raises(sgv.SgvError):  # only the official registry promotes
        reg.append(
            document,
            {
                **document["events"][0],
                "event": "promoted",
                "path": None,
                "evidence": {
                    "calibration_report_sha256": "a" * 64,
                    "gate_decision_sha256": "b" * 64,
                },
            },
        )


def test_init_refuses_an_existing_registry(official: Path) -> None:
    assert c.init_file(official, "official", "outro")[1] == 1


def run(*argv: str) -> tuple[int, dict[str, Any]]:
    out, err = io.StringIO(), io.StringIO()
    code = main.main(
        ["ops", *argv], {"DSGEOREF_LANGUAGE": "pt-BR"}, out, err, session=lambda _e: None
    )
    return code, json.loads(out.getvalue()) if out.getvalue() else {}


def test_the_cli_lists_shows_registers_and_retires(tmp_path: Path) -> None:
    code, report = run("quality-profile-list", str(OFFICIAL_DIR))
    assert code == 0 and report["profiles"][0]["state"] == "candidate"
    code, shown = run("quality-profile-show", str(OFFICIAL_DIR), "sgv-aerofoto-historica@0.1.0")
    assert code == 0 and shown["document"] == EXAMPLE
    folder = tmp_path / "r"
    assert run("quality-profile-init", str(folder), "--kind", "official", "--id", "cli")[0] == 0
    args = ["--by", "owner", "--reason", "teste"]
    assert run("quality-profile-register", str(folder), str(EXAMPLE_PATH), *args)[0] == 0
    assert run("quality-profile-retire", str(folder), "sgv-aerofoto-historica@0.1.0", *args)[0] == 0
    assert run("quality-profile-show", str(folder), "nada@1.0.0")[0] == 3
