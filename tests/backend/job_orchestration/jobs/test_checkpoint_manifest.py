"""The checkpoint manifest validator agrees with its published schema (EPIC-066 Lote 1)."""

import hashlib
import json
from pathlib import Path

import pytest
from dsgeorref.contexts.job_orchestration.domain.jobs.checkpoints import (
    canonical,
    check_manifest,
    compat_digest,
    mismatch,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from jsonschema import Draft202012Validator

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "contracts").is_dir())
SCHEMA = json.loads(
    (
        ROOT / "contracts/contexts/job_orchestration/job"
        / "checkpoints-canonicos-manifests-de-compatibilidade-ret/checkpoint-manifest.schema.json"
    ).read_text(encoding="utf-8")
)  # fmt: skip
DIGEST = "ab" * 32
VALID = {"format": "mosaic-state/2", "codeVersion": "1.4.0+cpu", "inputs": {"image": DIGEST},
         "schemas": {"plan": "3", "anchors/set": "1.0.0"}}  # fmt: skip

ACCEPTED = (
    VALID,
    {**VALID, "inputs": {}, "schemas": {}},
    {**VALID, "inputs": {f"i{n}": DIGEST for n in range(64)}},
    {**VALID, "format": "a" * 128},
    {**VALID, "codeVersion": "V" * 64},
)
REFUSED = (
    None,
    [VALID],
    "a" * 64,
    {k: v for k, v in VALID.items() if k != "schemas"},
    {**VALID, "extra": 1},
    {**VALID, "format": "Mosaic"},
    {**VALID, "format": "-mosaic"},
    {**VALID, "format": "a" * 129},
    {**VALID, "format": 2},
    {**VALID, "codeVersion": "1.0 beta"},
    {**VALID, "codeVersion": "V" * 65},
    {**VALID, "inputs": {"image": DIGEST.upper()}},
    {**VALID, "inputs": {"image": DIGEST[:-1]}},
    {**VALID, "inputs": {"Image": DIGEST}},
    {**VALID, "inputs": {f"i{n}": DIGEST for n in range(65)}},
    {**VALID, "inputs": [DIGEST]},
    {**VALID, "schemas": {"plan": 3}},
    {**VALID, "schemas": {"plan": "ã"}},
)


@pytest.mark.parametrize("manifest", ACCEPTED)
def test_both_accept(manifest):
    assert Draft202012Validator(SCHEMA).is_valid(manifest)
    assert check_manifest(manifest) == manifest


@pytest.mark.parametrize("manifest", REFUSED)
def test_both_refuse(manifest):
    assert not Draft202012Validator(SCHEMA).is_valid(manifest)
    with pytest.raises(JobError) as error:
        check_manifest(manifest)
    assert error.value.code == "invalid_input"


def test_the_canonical_text_ignores_key_order_and_is_ascii():
    reordered = {"schemas": {"anchors/set": "1.0.0", "plan": "3"}, "inputs": {"image": DIGEST},
                 "codeVersion": "1.4.0+cpu", "format": "mosaic-state/2"}  # fmt: skip
    text = canonical(check_manifest(VALID))
    assert text == canonical(check_manifest(reordered))
    assert text == (
        '{"codeVersion":"1.4.0+cpu","format":"mosaic-state/2",'
        f'"inputs":{{"image":"{DIGEST}"}},"schemas":{{"anchors/set":"1.0.0","plan":"3"}}}}'
    )
    assert compat_digest(text) == hashlib.sha256(text.encode("ascii")).hexdigest()


def test_the_checked_manifest_is_a_copy():
    manifest = {**VALID, "inputs": dict(VALID["inputs"])}
    checked = check_manifest(manifest)
    manifest["inputs"]["mask"] = DIGEST
    assert checked["inputs"] == {"image": DIGEST}


@pytest.mark.parametrize(
    ("changes", "fields"),
    (
        ({}, []),
        ({"format": "mosaic-state/3"}, ["format"]),
        ({"codeVersion": "1.5.0"}, ["codeVersion"]),
        ({"inputs": {"image": "cd" * 32}}, ["inputs.image"]),
        ({"inputs": {}}, ["inputs.image"]),  # a name on one side only counts
        ({"inputs": {"image": DIGEST, "mask": DIGEST}}, ["inputs.mask"]),
        ({"schemas": {"plan": "3"}}, ["schemas.anchors/set"]),
        (
            {"format": "x", "codeVersion": "2", "inputs": {"mask": DIGEST}, "schemas": {}},
            ["codeVersion", "format", "inputs.image", "inputs.mask", "schemas.anchors/set",
             "schemas.plan"],
        ),
    ),
)  # fmt: skip
def test_mismatch_names_every_declared_difference_sorted(changes, fields):
    declared = check_manifest({**VALID, **changes})
    assert mismatch(declared, check_manifest(VALID)) == fields
    assert mismatch(check_manifest(VALID), declared) == fields  # symmetric
