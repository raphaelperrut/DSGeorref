"""EPIC-051 Lote 2: `ops estimation-probe`, the estimator against its recorded golden (D3)."""

import io
import json
from pathlib import Path

import jsonschema
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.georeferencing.adapters.vision import estimation_probe as probe
from dsgeorref_geo.contexts.georeferencing.domain.homography import IMPLEMENTATIONS

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
GOLDEN = ROOT / probe.GOLDEN
SCHEMA = json.loads(
    (
        ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia/"
        "estimation-probe.schema.json"
    ).read_text(encoding="utf-8")
)


def _golden() -> dict:
    data: dict = json.loads(GOLDEN.read_text(encoding="utf-8"))
    return data


def _changed(tmp_path: Path, change) -> Path:
    document = _golden()
    change(document["runs"])
    path = tmp_path / "golden.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_the_recorded_golden_holds_here() -> None:
    """The golden in the repository was recorded with this lock (Linux, OpenCV 5.1.0); this
    is also what the CI checks on every change of the estimator."""
    report, code = probe.estimation_probe_file(GOLDEN, None)
    jsonschema.validate(report, SCHEMA)
    assert code == 0 and report["verdict"] == "compatible"
    methods = {(r["scene"], r["method"]) for r in report["runs"]}
    assert len(methods) == len(probe.SCENES) * len(IMPLEMENTATIONS)
    assert all(r["status"] == "estimated" and r["truth_error_px"] < 1.0 for r in report["runs"])
    assert probe.probe_runs() == probe.probe_runs()  # the same seeds give the same runs


def test_what_moved_is_said_with_its_size(tmp_path: Path) -> None:
    def shift(runs) -> None:
        runs[0]["corners"][2][0] += 0.8

    def inliers(runs) -> None:
        runs[1]["inliers"] += 2

    def implementation(runs) -> None:
        runs[2]["implementation_sha256"] = "0" * 64

    def missing(runs) -> None:
        runs.pop()

    for change, words in (
        (shift, "cantos a 0.800 px"),
        (inliers, "(±1)"),
        (implementation, "difere da do gabarito"),
        (missing, "sem gabarito"),
    ):
        report, code = probe.estimation_probe_file(_changed(tmp_path, change), None)
        jsonschema.validate(report, SCHEMA)
        problems = [p for r in report["runs"] for p in r["problems"]]
        assert code == 3 and report["verdict"] == "incompatible"
        assert len(problems) == 1 and words in problems[0], problems

    def small(runs) -> None:
        runs[0]["corners"][0][1] += 0.3
        runs[0]["inliers"] -= 1

    # within the tolerance nothing is reported
    assert probe.estimation_probe_file(_changed(tmp_path, small), None)[1] == 0


def test_unreadable_golden_and_record(tmp_path: Path) -> None:
    assert probe.estimation_probe_file(tmp_path / "nada.json", None)[1] == 1
    (tmp_path / "torto.json").write_text("{", encoding="utf-8")
    assert probe.estimation_probe_file(tmp_path / "torto.json", None)[1] == 1
    recorded = tmp_path / "novo.json"
    summary, code = probe.estimation_probe_file(None, recorded)
    assert code == 0 and summary["runs"] == len(probe.SCENES) * 2
    assert json.loads(recorded.read_text("utf-8"))["runs"] == _golden()["runs"]


def test_the_cli_runs_the_probe() -> None:
    env, out = {"DSGEOREF_LANGUAGE": "pt-BR"}, io.StringIO()
    argv = ["ops", "estimation-probe", "--golden", str(GOLDEN)]
    assert main.main(argv, env, out, io.StringIO()) == 0
    assert json.loads(out.getvalue())["verdict"] == "compatible"
