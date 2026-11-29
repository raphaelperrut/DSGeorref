"""The lock matches what pyproject.toml declares (audit 2026-11-27, item 5).

uv.lock was resolved from the approved offline snapshot (TASK-0773: a local index,
static dependency metadata, no pre-releases), so a plain `uv lock --check` against PyPI
always reports a difference, and regenerating the lock would change the provenance of
every package. The CI installs with `uv sync --frozen`, which does not notice a
pyproject.toml edited without relocking. This test closes exactly that gap: every
dependency, dependency group and constraint of pyproject.toml must be what the lock
recorded, and nothing else.
"""

import re
import tomllib
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
LOCK = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
REQUIREMENT = re.compile(r"^([A-Za-z0-9._-]+)(?:\[([^\]]+)\])?\s*(.*)$")


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def declared(requirement):
    match = REQUIREMENT.match(requirement.strip())
    assert match, requirement
    name, extras, specifier = match.groups()
    extras = tuple(sorted(e.strip() for e in extras.split(","))) if extras else ()
    return normalize(name), extras, specifier.replace(" ", "")


def locked(entry):
    return (
        normalize(entry["name"]),
        tuple(sorted(entry.get("extras", []))),
        entry.get("specifier", "").replace(" ", ""),
    )


ROOT_PACKAGE = next(p for p in LOCK["package"] if p.get("source", {}).get("virtual") == ".")


def test_dependencies_are_the_locked_ones():
    wanted = {declared(r) for r in PYPROJECT["project"]["dependencies"]}
    recorded = {locked(e) for e in ROOT_PACKAGE["metadata"]["requires-dist"]}
    assert wanted == recorded


def test_dependency_groups_are_the_locked_ones():
    groups = PYPROJECT["dependency-groups"]
    recorded = ROOT_PACKAGE["metadata"]["requires-dev"]
    assert set(groups) == set(recorded)
    for group, requirements in groups.items():
        assert {declared(r) for r in requirements} == {locked(e) for e in recorded[group]}, group


def test_constraints_are_the_locked_ones():
    wanted = {declared(r) for r in PYPROJECT["tool"]["uv"]["constraint-dependencies"]}
    recorded = {locked(e) for e in LOCK["manifest"]["constraints"]}
    assert wanted == recorded


def test_every_pinned_version_is_the_installed_one():
    """Each exact pin of pyproject.toml is the version the lock installs."""
    versions = {normalize(p["name"]): p["version"] for p in LOCK["package"] if "version" in p}
    pins = [
        *PYPROJECT["project"]["dependencies"],
        *PYPROJECT["tool"]["uv"]["constraint-dependencies"],
    ]
    for group in PYPROJECT["dependency-groups"].values():
        pins += group
    for requirement in pins:
        name, _extras, specifier = declared(requirement)
        if specifier.startswith("=="):
            assert versions[name] == specifier[2:], requirement


def test_the_lock_keeps_the_snapshot_resolution():
    assert LOCK["options"]["prerelease-mode"] == "disallow"
    assert LOCK["manifest"]["dependency-metadata"], "static metadata of the approved snapshot"
