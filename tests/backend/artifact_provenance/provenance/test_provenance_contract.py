"""EPIC-026 Lote 1: the provenance contract and the runner manifest (REQ-ART-001,
REQ-AI-005, BC-013) — schema, examples and the fail-closed domain reader agree."""

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.artifact_provenance.domain import provenance as prov

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/artifact_provenance/dat/proveniencia-e-lineage-de-artefatos"
SCHEMA = json.loads((CONTRACT / "provenance.schema.json").read_text(encoding="utf-8"))
CLASSIC = json.loads((CONTRACT / "examples/provenance.example.json").read_text(encoding="utf-8"))
MODEL = json.loads(
    (CONTRACT / "examples/provenance-model.example.json").read_text(encoding="utf-8")
)
CHECKER = jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker())
Doc = dict[str, Any]


@pytest.mark.parametrize("example", [CLASSIC, MODEL], ids=["classic", "model"])
def test_examples_agree_with_the_schema_and_the_domain(example: Doc) -> None:
    CHECKER.validate(example)
    record = prov.parse_provenance(example)
    assert record.sha256 == prov.digest(example)
    assert record.runner.kind in ("classic", "model") and record.items and record.inputs


def test_the_runner_manifest_records_what_ran_where_and_how() -> None:
    classic = prov.parse_provenance(CLASSIC).runner
    assert (classic.kind, classic.model, classic.device, classic.precision) == (
        "classic",
        None,
        ("cpu", None),
        "fp32",
    )
    assert [s for s, _ in classic.preprocessing] == ["grayscale", "resample", "clahe"]
    model = prov.parse_provenance(MODEL).runner
    assert (
        model.model is not None
        and model.model.sha256 == "8" * 64
        and model.device == ("cuda", "NVIDIA RTX 3060")
    )


def test_the_digest_covers_every_field() -> None:
    other = copy.deepcopy(CLASSIC)
    other["activity"]["runner"]["libraries"]["opencv"] = "5.1.1"
    assert prov.parse_provenance(other).sha256 != prov.parse_provenance(CLASSIC).sha256


def _set(path: str, value: Any) -> Callable[[Doc], None]:
    def change(document: Doc) -> None:
        *keys, last = path.split(".")
        node: Any = document
        for key in keys:
            node = node[int(key)] if key.isdigit() else node[key]
        node[last] = value

    return change


BAD: dict[str, tuple[Callable[[Doc], None], bool]] = {  # change, also caught by the schema
    "version": (_set("schema_version", "2.0.0"), True),
    "unknown_key": (_set("extra", 1), True),
    "no_items": (_set("artifact_set.items", []), True),
    "item_path_escape": (_set("artifact_set.items.0.name", "../fora.json"), True),
    "item_bad_sha": (_set("artifact_set.items.0.sha256", "x"), True),
    "item_bad_media": (_set("artifact_set.items.0.media_type", "json"), True),
    "repeated_item_name": (
        lambda d: d["artifact_set"]["items"].append(copy.deepcopy(d["artifact_set"]["items"][0])),
        False,
    ),
    "retention": (_set("artifact_set.retention", "forever"), True),
    "no_inputs": (_set("inputs", []), True),
    "origin_kind": (_set("inputs.0.origin.kind", "web"), True),
    "item_is_its_own_input": (
        lambda d: d["inputs"][0].update(sha256=d["artifact_set"]["items"][0]["sha256"]),
        False,
    ),
    "ends_before_start": (_set("activity.ended_at", "2026-12-06T17:00:00Z"), False),
    "naive_time": (_set("activity.started_at", "2026-12-06T18:00:00"), False),
    "classic_with_model": (
        _set(
            "activity.runner.model",
            {"name": "x", "version": "1", "sha256": "8" * 64, "license": "MIT"},
        ),
        True,
    ),
    "model_without_model": (_set("activity.runner.kind", "model"), True),
    "device": (_set("activity.runner.device.kind", "tpu"), True),
    "precision": (_set("activity.runner.precision", "fp8"), True),
    "no_libraries": (_set("activity.runner.libraries", {}), True),
    "runner_version": (_set("activity.runner.runner_version", "v1"), True),
    "bool_seed": (_set("activity.runner.seed", True), False),
    "step_params": (_set("activity.runner.preprocessing.0.params", []), True),
    "two_policies_same_kind": (
        lambda d: d["policies"].append(copy.deepcopy(d["policies"][0])),
        False,
    ),
    "status": (_set("outcome.status", "partial"), True),
    "rejected_without_class": (_set("outcome.verdict.failure_class", None), False),
    "accepted_with_class": (_set("outcome.verdict.verdict", "accepted"), False),
}


@pytest.mark.parametrize("case", sorted(BAD))
def test_a_broken_document_fails_closed(case: str) -> None:
    change, schema_too = BAD[case]
    document = copy.deepcopy(CLASSIC)
    change(document)
    with pytest.raises(prov.ProvenanceError):
        prov.parse_provenance(document)
    if schema_too:
        assert list(CHECKER.iter_errors(document))
