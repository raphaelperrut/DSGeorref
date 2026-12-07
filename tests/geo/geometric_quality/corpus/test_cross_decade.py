"""EPIC-028 Lote 1 (REQ-SCP-001): the pipeline serves images of any decade, sensor and
quality. Period, sensor and quality are data of the corpus (strata), never constants of
the code: a corpus with no 1960s image, three decades and two sensors goes through
validation, the stratified report and the stratified promotion gate untouched."""

import ast
import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from conftest import gate, results
from dsgeorref_geo.contexts.geometric_quality.domain import corpus

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
GEO = ROOT / "src/geo/dsgeorref_geo"
DECADE = {"faixa-a": 1955, "faixa-b": 1985, "cena-c": 2015}  # none of them the 1960s
SENSOR = {"faixa-a": "aerofoto_pb", "faixa-b": "aerofoto_pb", "cena-c": "satelite_pan"}
QUALITY = {"ondulado": "boa", "plano": "ruim"}
# Numbers in 1900..2099 that are not years, each with its reason.
NOT_YEARS = {
    ("contexts/geometric_quality/domain/sgv/lineage.py", 2000): "tamanho máximo da justificativa"
}


def _json(name: str) -> dict[str, Any]:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


def cross_decade() -> dict[str, Any]:
    """The example corpus with other decades and the canonical axes sensor and quality."""
    document = copy.deepcopy(_json("examples/corpus-manifest.example.json"))
    document["strata"] = {
        "decade": sorted(DECADE.values()),
        "sensor": sorted(set(SENSOR.values())),
        "quality": sorted(set(QUALITY.values())),
    }
    for asset in document["assets"]:
        group = next(g for g in DECADE if asset["asset_id"].startswith(g))
        asset["decade"] = DECADE[group] if asset["role"] == "target" else max(DECADE.values())
    for pair in document["pairs"]:
        group = next(g for g in DECADE if pair["target_asset_id"].startswith(g))
        pair["strata"] = {
            "decade": DECADE[group],
            "sensor": SENSOR[group],
            "quality": QUALITY[pair["strata"]["terrain"]],
        }
    return document


def test_cross_decade_corpus_and_no_temporal_hardcode() -> None:
    """REQ-SCP-001 canonical test: a corpus of 1955, 1985 and 2015, aerial and satellite,
    good and poor, is valid, reported and gated per decade, sensor and quality; and the
    geo pipeline carries no year or decade as a constant."""
    manifest = corpus.validate(corpus.parse(cross_decade()))
    report = corpus.report(manifest)
    for split in ("development", "validation_protected", "holdout_blind"):
        assert set(report["splits"][split]["strata"]) == {"decade", "sensor", "quality"}
    assert report["splits"]["holdout_blind"]["strata"]["sensor"] == {"satelite_pan": 3}
    assert report["splits"]["development"]["strata"]["decade"] == {"1955": 2}
    assert report["gaps"] == []  # every declared value has pairs
    decision = _gate(manifest)
    positives = next(d for d in decision["dimensions"] if d["dimension"] == "aceite_positivo")
    assert set(positives["observed"]) == {
        "decade=2015",
        "sensor=satelite_pan",
        "quality=boa",
        "quality=ruim",
        "total",
    }
    assert _year_constants() == []


def _gate(manifest: corpus.Manifest) -> dict[str, Any]:
    """The gate 2.0 on the example candidate's blind result, a first promotion (no
    baseline), with one development sentinel of this corpus."""
    sentinels = {
        "schema_version": "1.0.0",
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "set_version": "1.0.0",
        "sentinels": [{"pair_id": "faixa-a-par-1", "expect": "accepted", "reason": "limpo"}],
    }
    pin = hashlib.sha256(json.dumps(sentinels).encode()).hexdigest()
    profile = {**_json("examples/promotion-profile.example.json"), "baseline": None}
    profile["sentinels"] = {"set_version": "1.0.0", "sha256": pin}
    documents = [{**r, "corpus_digest": manifest.digest} for r in results()]
    documents = [d for d in documents if d["split"] != "validation_protected"]
    proof = corpus.Evidence(corpus.parse_sentinels(sentinels), pin)
    return gate(manifest, documents, profile, proof)


def test_a_declared_value_without_pairs_is_a_gap() -> None:
    document = cross_decade()
    document["strata"]["sensor"].append("satelite_multi")
    report = corpus.report(corpus.validate(corpus.parse(document)))
    assert "sensor=satelite_multi" in report["gaps"]


def test_a_pair_from_an_undeclared_decade_is_refused() -> None:
    document = cross_decade()
    document["pairs"][0]["strata"]["decade"] = 1960
    assert any("década" in p for p in corpus.violations(corpus.parse(document)))


def _year_constants() -> list[str]:
    """Integer literals that look like years, and strings naming a decade, outside
    docstrings, in the geo pipeline (BC-005, BC-006, BC-007)."""
    found = []
    for path in sorted(GEO.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
            and node.body
            and isinstance(node.body[0], ast.Expr)
        }
        relative = path.relative_to(GEO).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or id(node) in docs:
                continue
            value = node.value
            if isinstance(value, int) and not isinstance(value, bool) and 1900 <= value <= 2099:
                if (relative, value) not in NOT_YEARS:
                    found.append(f"{relative}:{node.lineno}: {value}")
            elif isinstance(value, str) and re.search(
                r"\b(19|20)[0-9]0s\b|\banos (19)?[0-9]0\b", value
            ):
                found.append(f"{relative}:{node.lineno}: {value[:40]!r}")
    return found
