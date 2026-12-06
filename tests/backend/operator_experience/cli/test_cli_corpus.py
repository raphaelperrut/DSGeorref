"""EPIC-021 Lotes 2 and 4: `dsgeorref ops corpus-verify`, `corpus-report` and `corpus-gate`.

Both read a corpus manifest; neither opens a session, a database or the broker.
"""

import io
import json
from pathlib import Path

import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main, ops

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
EXAMPLE = (
    ROOT
    / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
    / "examples/corpus-manifest.example.json"
)


def refuse(_env):
    raise AssertionError("ops corpus-* opens no session")


def run(argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    code = main.main(argv, env or {"DSGEOREF_LANGUAGE": "pt-BR"}, out, err, session=refuse)
    return code, out.getvalue(), err.getvalue()


def test_report_prints_the_stratification_report():
    code, out, _ = run(["ops", "corpus-report", str(EXAMPLE)])
    report = json.loads(out)
    assert code == 0 and report["corpus_id"] == "corpus-exemplo"
    assert report["gaps"] == ["decade=2020"]


def test_verify_exits_3_when_files_are_missing(tmp_path):
    code, out, _ = run(["ops", "corpus-verify", str(EXAMPLE), "--root", str(tmp_path)])
    report = json.loads(out)
    assert code == 3 and report["ok"] is False
    assert any("arquivo ausente" in p for p in report["problems"])


def test_verify_exits_1_without_root_or_with_an_unreadable_manifest(tmp_path):
    assert run(["ops", "corpus-verify", str(EXAMPLE)])[0] == 1
    broken = tmp_path / "x.json"
    broken.write_text("[", encoding="utf-8")
    assert run(["ops", "corpus-report", str(broken)])[0] == 1


def test_missing_geo_package_is_reported_not_raised(monkeypatch):
    monkeypatch.setattr(ops, "CORPUS", "dsgeorref_geo.nao_existe")
    code, _, err = run(["ops", "corpus-report", str(EXAMPLE)])
    assert code == 1 and "corpus" in err


@pytest.mark.parametrize(
    "action",
    [
        "corpus-verify",
        "corpus-report",
        "corpus-gate",
        "georef-run",
        "georef-evaluate",
        "georef-search",
        "georef-search-evaluate",
        "georef-verify",
    ],
)
def test_commands_are_registered(action):
    assert action in ops.COMMANDS


def _gate(*extra):
    result = str(EXAMPLE.parent / "benchmark-result.example.json")
    profile = str(EXAMPLE.parent / "promotion-profile.example.json")
    return run(
        ["ops", "corpus-gate", str(EXAMPLE), "--result", result, "--profile", profile, *extra]
    )


def test_gate_promotes_the_example_and_prints_every_dimension():
    code, out, _ = _gate()
    decision = json.loads(out)
    assert code == 0 and decision["decision"] == "PROMOTE"
    assert len(decision["dimensions"]) == 5 and decision["failed"] == []


def test_gate_exits_3_on_reject_and_1_on_unusable_input(tmp_path):
    contract = EXAMPLE.parent
    profile = json.loads((contract / "promotion-profile.example.json").read_text(encoding="utf-8"))
    profile["allow_contamination"] = False
    strict = tmp_path / "perfil.json"
    strict.write_text(json.dumps(profile), encoding="utf-8")
    result = str(contract / "benchmark-result.example.json")
    code, out, _ = run(
        ["ops", "corpus-gate", str(EXAMPLE), "--result", result, "--profile", str(strict)]
    )
    assert code == 3 and json.loads(out)["failed"] == ["contaminacao"]
    broken = tmp_path / "x.json"
    broken.write_text("[", encoding="utf-8")
    code, out, _ = run(
        ["ops", "corpus-gate", str(EXAMPLE), "--result", str(broken), "--profile", str(strict)]
    )
    assert code == 1 and json.loads(out)["decision"] == "REJECT"
