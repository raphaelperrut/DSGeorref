"""EPIC-021 Lote 3: the real AST-10 / MI 1991 corpus manifest stays valid and consistent."""

import json
from pathlib import Path

import jsonschema
from dsgeorref_geo.contexts.geometric_quality.domain import corpus
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.report import target_splits
from dsgeorref_geo.contexts.georeferencing.domain.homography import profile_digest
from dsgeorref_geo.contexts.reference_discovery.domain.search import parse_search_profile

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CORPUS = ROOT / "infra/benchmarks/corpora/ast10-mi1991"
SCHEMA = ROOT / (
    "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado/"
    "corpus-manifest.schema.json"
)


def _load(name: str) -> dict:
    return json.loads((CORPUS / name).read_text(encoding="utf-8"))


def test_manifest_is_valid_and_matches_the_recorded_reports() -> None:
    document = _load("corpus-manifest.json")
    jsonschema.validate(document, json.loads(SCHEMA.read_text(encoding="utf-8")))
    manifest = corpus.validate(corpus.parse(document))
    verified = _load("relatorio-verificacao.json")
    assert verified["ok"] and verified["problems"] == []
    assert verified["corpus_digest"] == manifest.digest
    assert _load("relatorio-corpus.json") == corpus.report(manifest)


def test_shape_of_corpus_v1() -> None:
    document = _load("corpus-manifest.json")
    manifest = corpus.parse(document)
    kinds = [p.kind for p in manifest.pairs]
    assert kinds.count("positive") == 33 and kinds.count("negative") == 15
    assert sum(g.points for g in manifest.gcp_sets) == 759
    assert all(p.window is not None for p in manifest.pairs)
    assert document["storage"] == {"root_env": "DSGEOREF_CORPUS_ROOT", "in_repository": False}


def test_epic_023_development_baseline_matches_corpus_and_profile() -> None:
    """The recorded baseline is about this corpus and this profile; if either changes,
    the baseline is stale and must be run again (README: Benchmark do EPIC-023)."""
    baseline = _load("benchmark-epic-023-dev-classico.json")
    manifest = corpus.parse(_load("corpus-manifest.json"))
    profile = json.loads(
        (
            ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia/"
            "examples/matching-profile.example.json"
        ).read_text(encoding="utf-8")
    )
    assert baseline["corpus_digest"] == manifest.digest
    assert baseline["profile"]["sha256"] == profile_digest(profile)
    split_of = target_splits(manifest)
    development = {
        p.pair_id for p in manifest.pairs if split_of[p.target_asset_id] == "development"
    }
    assert {row["pair_id"] for row in baseline["pairs"]} == development
    assert set(baseline["splits"]) == {"development"}


def test_epic_022_search_baseline_matches_corpus_and_profile() -> None:
    """The recorded search baseline is about this corpus and this search profile; if either
    changes, it is stale and must be run again (README: Benchmark do EPIC-022)."""
    baseline = _load("benchmark-epic-022-dev-busca.json")
    manifest = corpus.parse(_load("corpus-manifest.json"))
    profile = json.loads(
        (
            ROOT / "contracts/contexts/reference_discovery/geo/busca-provavel/"
            "examples/search-profile.example.json"
        ).read_text(encoding="utf-8")
    )
    assert baseline["corpus_digest"] == manifest.digest
    assert baseline["profile"]["sha256"] == parse_search_profile(profile).sha256
    split_of = target_splits(manifest)
    development = {a.asset_id for a in manifest.assets if split_of.get(a.asset_id) == "development"}
    assert {row["target_id"] for row in baseline["targets"]} == development
    assert baseline["prior"] == {"kind": "sheet", "system": "MI", "code": "1991"}
