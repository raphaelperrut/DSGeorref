"""EPIC-105 Lote 1 (REQ-SCM-001, ADR-088): the one list of the formats left on disk agrees with
the code that writes and reads them and with their schemas, and never drops what a release wrote."""

import copy
import json
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
from dsgeorref.contexts.artifact_provenance.domain.formats import (
    NEWER,
    READABLE,
    REFUSED,
    RegistryError,
    parse_registry,
)
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[4]
HERE = ROOT / "contracts/contexts/artifact_provenance/dat/registro-de-formatos"
DOCUMENT = json.loads((HERE / "format-registry.json").read_text(encoding="utf-8"))
FORMATS = {f["format"]: f for f in DOCUMENT["formats"]}
# What the lots of the SPRINT-009 have (measured in a real one of 27/12/2026). This list is not
# to be edited: a version here is on somebody's disk.
SPRINT_009 = {
    "lot-photos": "1.1.0",
    "lot-package": "1.1.0",
    "lot-review": "1.0.0",
    "render-report": "1.1.0",
    "output-grid": "1.0.0",
    "sgv-verdict": "2.0.0",
    "relative-mosaic": "1.2.0",
    "lot-location": "1.0.0",
}


def _load(path: str) -> Any:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def _versions(schema: Any) -> list[str]:
    declared = schema["properties"]["schema_version"]
    return [declared["const"]] if "const" in declared else list(declared["enum"])


def _constant(where: str) -> set[str]:
    module, name = where.split(":")
    value = getattr(import_module(module), name)
    return {value} if isinstance(value, str) else set(value)


def test_the_registry_follows_its_schema_and_parses() -> None:
    schema = _load(str((HERE / "format-registry.schema.json").relative_to(ROOT)))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(DOCUMENT)
    assert set(parse_registry(DOCUMENT).formats) == set(FORMATS)


def test_every_versioned_schema_is_in_the_list_once() -> None:
    versioned = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "contracts").rglob("*.schema.json")
        if "schema_version" in _load(str(path.relative_to(ROOT))).get("properties", {})
    }
    listed = {f["schema"] for f in DOCUMENT["formats"]} | {o["schema"] for o in DOCUMENT["others"]}
    own = (HERE / "format-registry.schema.json").relative_to(ROOT).as_posix()
    assert listed == versioned - {own}


@pytest.mark.parametrize("name", sorted(FORMATS))
def test_a_format_agrees_with_the_code_and_with_its_schema(name: str) -> None:
    entry = FORMATS[name]
    written, reads = entry["writer"]["version"], set(entry["reads"])
    in_schema = set(_versions(_load(entry["schema"])))
    assert _constant(entry["writer"]["constant"]) == {written}
    assert written in in_schema
    if entry["readers"]:
        assert set().union(*(_constant(r) for r in entry["readers"])) == reads
    else:
        assert reads == in_schema


def test_what_the_sprint_009_wrote_still_opens() -> None:
    registry = parse_registry(DOCUMENT)
    assert set(registry.releases["sprint-009-complete"]) <= set(FORMATS)
    for name, version in SPRINT_009.items():
        assert registry.releases["sprint-009-complete"][name] == version
        assert registry.standing(name, version) == READABLE


def test_a_version_a_release_wrote_cannot_leave_the_list() -> None:
    document = copy.deepcopy(DOCUMENT)
    entry = next(f for f in document["formats"] if f["format"] == "lot-photos")
    entry["writer"]["version"], entry["reads"] = "1.2.0", ["1.2.0"]
    with pytest.raises(RegistryError, match=r"lot-photos 1\.1\.0.*deixou de ser lido"):
        parse_registry(document)
    entry["reads"] = ["1.1.0", "1.2.0"]
    assert parse_registry(document).standing("lot-photos", "1.1.0") == READABLE


def test_a_newer_minor_is_shown_and_an_unknown_major_is_refused() -> None:
    registry = parse_registry(DOCUMENT)
    judged = {v: registry.standing("lot-photos", v) for v in ("1.1.0", "1.9.0", "1.0.0", "2.0.0")}
    assert judged == {"1.1.0": READABLE, "1.9.0": NEWER, "1.0.0": REFUSED, "2.0.0": REFUSED}
    assert {registry.standing("lot-photos", v) for v in (None, 1, "1.1", "01.1.0")} == {REFUSED}
    assert registry.standing("formato-que-nao-existe", "1.0.0") == REFUSED


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["formats"].append(copy.deepcopy(d["formats"][0])), "formato repetido"),
        (lambda d: d["others"].append(copy.deepcopy(d["others"][0])), "schema repetido"),
        (lambda d: d["formats"][0].update(reads=["9.0.0"]), "não lê essa versão"),
        (lambda d: d["formats"][0].update(place="nuvem"), "inválidos"),
        (lambda d: d["formats"][0].pop("files"), "chaves inválidas"),
        (lambda d: d["others"][0].update(kind="outro"), "motivo desconhecido"),
        (lambda d: d.update(schema_version="2.0.0"), "schema_version"),
        (lambda d: d.update(extra=1), "chaves inválidas"),
    ],
)
def test_a_registry_that_contradicts_itself_is_refused(change: Any, message: str) -> None:
    document = copy.deepcopy(DOCUMENT)
    change(document)
    with pytest.raises(RegistryError, match=message):
        parse_registry(document)
