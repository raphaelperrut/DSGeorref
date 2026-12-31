"""EPIC-049 Lote 2 (ADR-090 D5): the AI of a recorded run, found again by its identity."""

import json

import pytest
from dsgeorref_ai.contexts.ai_recovery.adapters.escalation.reproducing import INFRA, matcher_of
from dsgeorref_ai.contexts.ai_recovery.domain import parse_manifest


def _runner(**changed):
    path = INFRA / "model-packs/loftr-outdoor-onnx-1.0.0.json"
    pack = parse_manifest(json.loads(path.read_text(encoding="utf-8")))
    model = {"name": pack.pack_id, "version": pack.version, "sha256": pack.sha256} | changed
    params = {"max_keypoints": 4096, "threads": 4}
    steps = [{"step": "clahe", "params": {}}, {"step": "matcher", "params": params}]
    return {"kind": "model", "model": model, "preprocessing": steps}


def test_only_the_very_same_pack_does_it_again(tmp_path):
    build = matcher_of([tmp_path])
    assert build({"kind": "classic", "model": None}) is None  # no AI was used
    with pytest.raises(ValueError, match="não conhece a IA"):
        build(_runner(version="9.0.0"))
    with pytest.raises(ValueError, match="não é a que casou a foto"):
        build(_runner(sha256="0" * 64))
    with pytest.raises(ValueError, match="não está nas pastas informadas"):
        build(_runner())  # the folder has nothing, and then has other files
    for name in ("features", "coarse", "fine"):
        (tmp_path / f"loftr_{name}.onnx").write_bytes(b"x")
    with pytest.raises(ValueError, match="não está nas pastas informadas"):
        build(_runner())
