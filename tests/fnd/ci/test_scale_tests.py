"""The scale tests run at night, on demand and in the pull request that closes an epic."""

import importlib.util
from pathlib import Path

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
SPEC = importlib.util.spec_from_file_location(
    "scale_tests", ROOT / ".github/scripts/scale_tests.py"
)
assert SPEC is not None and SPEC.loader is not None
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_night_and_manual_runs_always_include_them():
    assert module.runs_scale("schedule", None)
    assert module.runs_scale("workflow_dispatch", "")


def test_a_pull_request_that_closes_an_issue_includes_them():
    for body in ("Closes #231", "fecha o épico.\n\nfixes #12", "RESOLVED #7", "close #1"):
        assert module.runs_scale("pull_request", body), body


def test_other_pull_requests_and_pushes_skip_them():
    for body in (None, "", "EPIC-067 (#231), Lote 2", "closes the gap in #231", "Closes#231"):
        assert not module.runs_scale("pull_request", body), body
    assert not module.runs_scale("push", "Closes #231")


def test_the_output_is_the_run_tests_argument(tmp_path, monkeypatch):
    output = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("PR_BODY", "Lote 1")
    module.main()
    monkeypatch.setenv("PR_BODY", "Lote 3\n\nCloses #231")
    module.main()
    assert output.read_text().splitlines() == ["args=--no-scale", "args="]
