"""The full suite is skipped only when this exact tree was already verified."""

import importlib.util
import subprocess
from pathlib import Path

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
SPEC = importlib.util.spec_from_file_location(
    "already_verified", ROOT / ".github/scripts/already_verified.py"
)
assert SPEC is not None and SPEC.loader is not None
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)

A, B, H = "a" * 40, "b" * 40, "c" * 40


def test_bases_come_only_from_well_formed_titles():
    titles = [
        f"PR #7 · base {A}",
        "Merge pull request #7",
        f"PR #8 · base {B[:39]}",
        f"x · base {B}",
    ]
    assert module.tested_bases(titles) == [A, B]


def test_same_tree_needs_a_tested_base_that_merges_to_this_tree():
    merges = {(A, H): "tree-1", (B, H): "tree-2"}

    def merge(base, head):
        return merges.get((base, head))

    assert module.same_tree("tree-1", H, [B, A], merge)
    assert not module.same_tree("tree-3", H, [A, B], merge)
    assert not module.same_tree("tree-1", H, [], merge)
    assert not module.same_tree("tree-1", H, ["not-a-sha"], lambda base, head: "tree-1")


def test_merged_tree_matches_a_real_merge(tmp_path):
    def run(*args):
        return subprocess.run(
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    (tmp_path / "a.txt").write_text("a\n")
    run("add", ".")
    run("commit", "-q", "-m", "base")
    base = run("rev-parse", "HEAD")
    run("checkout", "-q", "-b", "feature")
    (tmp_path / "b.txt").write_text("b\n")
    run("add", ".")
    run("commit", "-q", "-m", "feature")
    head = run("rev-parse", "HEAD")
    run("checkout", "-q", "main")
    run("merge", "-q", "--no-ff", "-m", "merge", head)
    merged = run("rev-parse", "HEAD^{tree}")

    old = Path.cwd()
    try:
        import os

        os.chdir(tmp_path)
        assert module.merged_tree(base, head) == merged
        assert module.merged_tree("f" * 40, head) is None  # unknown base: not verified
    finally:
        os.chdir(old)


def test_any_failure_to_decide_runs_the_suite(tmp_path, monkeypatch):
    output = tmp_path / "out"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_SHA", H)
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))

    def broken(path):
        raise RuntimeError("API down")

    monkeypatch.setattr(module, "api", broken)
    assert module.main() == 0
    assert output.read_text() == "verified=false\n"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")  # never skipped
    assert module.main() == 0
    assert output.read_text().splitlines()[-1] == "verified=false"
