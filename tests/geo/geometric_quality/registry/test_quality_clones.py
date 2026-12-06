"""EPIC-025 Lote 3: audited custom clones — built from an official profile, registered in
a custom registry, checked against the parent on every read (REQ-QUAL-004, D2, D5)."""

import io
import json
import shutil
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.geometric_quality.adapters.profiles import cloning
from dsgeorref_geo.contexts.geometric_quality.adapters.profiles import commands as c
from dsgeorref_geo.contexts.geometric_quality.domain import sgv

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACTS = ROOT / "contracts/contexts/geometric_quality/geo"
PROFILE_SCHEMA = json.loads(
    (CONTRACTS / "strong-geometric-verifier/sgv-profile.schema.json").read_text(encoding="utf-8")
)
SOURCE = "sgv-aerofoto-historica@0.1.0"
DAY = "2026-12-06"


@pytest.fixture
def registries(tmp_path: Path) -> tuple[Path, Path]:
    official = tmp_path / "oficial"
    shutil.copytree(ROOT / "infra/quality-profiles/official", official)
    custom = tmp_path / "custom"
    assert c.init_file(custom, "custom", "instancia")[1] == 0
    return official, custom


def clone(official: Path, custom: Path, *sets: str, **options: Any) -> tuple[dict[str, Any], int]:
    base = {
        "sets": list(sets),
        "by": "operador",
        "reason": "projeto com aceite mais conservador",
        "at": DAY,
    }
    new_id = options.pop("new_id", "sgv-aerofoto-historica-rigido")
    return cloning.clone_file(
        custom, official, options.pop("source", SOURCE), new_id, {**base, **options}
    )


def test_a_stricter_clone_is_registered_with_its_lineage(registries: tuple[Path, Path]) -> None:
    official, custom = registries
    report, code = clone(
        official, custom, "nonaffine_residual_m=20,80", "coverage_hull=0.5,0.2", min_inliers=20
    )
    assert code == 0 and report["registered"] == "sgv-aerofoto-historica-rigido@1.0.0"
    shown, code = c.show_file(custom, report["registered"], official)
    assert code == 0 and shown["state"] == "active" and shown["parent_state"] == "candidate"
    document = shown["document"]
    jsonschema.validate(document, PROFILE_SCHEMA)
    parent = sgv.parse_sgv_profile(c.show_file(official, SOURCE)[0]["document"])
    assert document["lineage"] == {
        "origin": "custom",
        "parent": {
            "profile_id": parent.profile_id,
            "profile_version": parent.profile_version,
            "sha256": parent.sha256,
        },
        "author": "operador",
        "created": DAY,
        "justification": "projeto com aceite mais conservador",
    }
    assert document["review"]["nonaffine_residual_m"] == {"accept": 20.0, "reject": 80.0}
    assert document["hard_limits"]["min_inliers"] == 20
    assert [h["event"] for h in shown["history"]] == ["registered"]
    assert shown["history"][0]["by"] == "operador"


@pytest.mark.parametrize(
    ("sets", "options"),
    [
        (["nonaffine_residual_m=40,150"], {}),  # lower is better: a higher reject loosens
        (["coverage_hull=0.3,0.1"], {}),  # higher is better: a lower accept loosens
        ([], {"min_inliers": 10}),
        (["nonaffine_residual_m=20,80", "inlier_ratio=0.2,0.05"], {}),  # one loosens
    ],
)
def test_a_clone_that_loosens_is_refused_and_nothing_is_written(
    registries: tuple[Path, Path], sets: list[str], options: dict[str, Any]
) -> None:
    official, custom = registries
    before = (custom / "registry.json").read_text(encoding="utf-8")
    report, code = clone(official, custom, *sets, **options)
    assert code == 3 and "afrouxaria" in report["problems"][0]
    assert (custom / "registry.json").read_text(encoding="utf-8") == before
    assert list((custom / "profiles").glob("*.json")) == []


@pytest.mark.parametrize("case", ["unknown_gate", "malformed_value", "not_custom", "no_parent"])
def test_bad_requests(registries: tuple[Path, Path], case: str) -> None:
    official, custom = registries
    if case == "unknown_gate":
        assert clone(official, custom, "gate_inventado=1,2")[1] == 1
    elif case == "malformed_value":
        assert clone(official, custom, "coverage_hull=0.5")[1] == 1
    elif case == "not_custom":
        assert (
            cloning.clone_file(official, official, SOURCE, "x-y", {"by": "a", "reason": "b"})[1]
            == 1
        )
    else:
        assert clone(official, custom, source="nada@1.0.0")[1] == 3


def test_a_retired_parent_is_not_cloned_but_its_clones_stay(registries: tuple[Path, Path]) -> None:
    official, custom = registries
    assert clone(official, custom, "nonaffine_residual_m=20,80")[1] == 0
    assert c.retire_file(official, SOURCE, "owner", "substituído", DAY)[1] == 0
    report, code = clone(official, custom, new_id="outro-clone")
    assert code == 3 and "aposentado" in report["problems"][0]
    listed, code = c.list_file(custom, official)
    assert code == 0 and [r["parent_state"] for r in listed["profiles"]] == ["retired"]


def test_a_clone_edited_on_disk_is_caught_against_its_parent(registries: tuple[Path, Path]) -> None:
    """Even a forged registry (document and event rewritten together) fails: the clone
    is checked against its parent on every read, not only when it was made."""
    official, custom = registries
    clone(official, custom, "nonaffine_residual_m=20,80")
    path = custom / "profiles/sgv-aerofoto-historica-rigido@1.0.0.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["review"]["nonaffine_residual_m"] = {"accept": 200, "reject": 900}
    path.write_text(json.dumps(document), encoding="utf-8")
    report, code = c.list_file(custom, official)
    assert code == 3 and report["problems"]


def run(*argv: str) -> tuple[int, dict[str, Any]]:
    out, err = io.StringIO(), io.StringIO()
    code = main.main(
        ["ops", *argv], {"DSGEOREF_LANGUAGE": "pt-BR"}, out, err, session=lambda _e: None
    )
    return code, json.loads(out.getvalue()) if out.getvalue() else {}


def test_the_cli_clones_and_lists(registries: tuple[Path, Path]) -> None:
    official, custom = registries
    code, report = run(
        "quality-profile-clone",
        str(custom),
        "--official",
        str(official),
        "--from",
        SOURCE,
        "--id",
        "sgv-rigido",
        "--set",
        "nonaffine_residual_m=20,80",
        "--min-inliers",
        "18",
        "--by",
        "operador",
        "--reason",
        "teste",
    )
    assert code == 0 and report["registered"] == "sgv-rigido@1.0.0"
    assert run("quality-profile-list", str(custom))[0] == 1  # a custom registry needs --official
    code, listed = run("quality-profile-list", str(custom), "--official", str(official))
    assert code == 0 and listed["profiles"][0]["state"] == "active"
