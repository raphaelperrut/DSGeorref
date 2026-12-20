"""REQ-SRC-004 (EPIC-059 Lote 4, ADR-068 D8): the spatiotemporal search uses the area, the
epoch and the uncertainty of the photos, expands in bounded steps within a budget, ranks
the scenes with explained contributions, is reproducible from its recorded answers, and
the ProcessingPlan that runs it pins its profile, its request and the recipes of the
alternative references by SHA-256, with the capability `busca-espacotemporal@1.0.0`."""

import copy
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.processing_plan.adapters.catalog.loading import load_catalogs
from dsgeorref.contexts.processing_plan.domain import catalog, plan
from dsgeorref_geo.contexts.reference_discovery.domain import scenes as sc
from dsgeorref_geo.contexts.reference_discovery.domain.search.fields import digest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
OFFICIAL = ROOT / "infra/processing-plan"
PLANNING = ROOT / "contracts/contexts/processing_plan/geo/etapas-e-capabilities"
SEARCH = ROOT / "contracts/contexts/reference_discovery/geo/busca-espacotemporal"
PLAN_SCHEMA = ROOT / "contracts/domain/processing-plan.schema.json"
RECIPES = ROOT / "infra/discovery-profiles/receitas-de-referencia-0.1.0.json"
HEAD = {"search_id": "busca-plano", "created_at": "2026-12-17T00:00:00+00:00"}
WIDE = (-48.6, -13.8, -47.9, -13.0)


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _scene(scene_id: str, source: str, date: str, cloud: float | None) -> dict[str, Any]:
    w, s, e, n = WIDE
    ring = [[w, s], [e, s], [e, n], [w, n], [w, s]]
    return {"scene_id": scene_id, "source_id": source, "datetime": date, "cloud": cloud,
            "footprint": ring, "url": f"https://exemplo.invalid/{scene_id}.tif",
            "size_bytes": 1_000_000, "availability": "available"}  # fmt: skip


CATALOGUE = [
    _scene("cbers-2021", "cbers4a-wpm-pan", "2021-07-12", 5.0),
    _scene("tm-1985", "landsat-tm", "1985-08-01", 10.0),
    _scene("tm-1999", "landsat-tm", "1999-07-20", 0.0),
]


def _search(request: Any, profile: Any, catalogue: Sequence[dict[str, Any]] = CATALOGUE) -> Any:
    calls: list[str] = []

    def fetch(source: sc.Source, *_: Any) -> list[sc.Scene]:
        calls.append(source.source_id)
        return [sc.parse_scene(s) for s in catalogue if s["source_id"] == source.source_id]

    return sc.result_document(HEAD, request, profile, fetch), calls


def _plan(document: dict[str, Any], recipes: dict[str, Any]) -> dict[str, Any]:
    request = _json(PLANNING / "examples/plan-request.example.json")
    context = request["context"]
    context["evidence"] = ["target_image", "reference_raster", "approximate_location"]
    context["profiles"] |= {
        "scene_search_profile": document["profile"]["sha256"],
        "scene_search_request": document["request_sha256"],
        "reference_recipes": digest(recipes),
    }
    context["budget"]["network"] = True  # the catalogues are on the network
    request["choices"] = {"reference_search": "busca-espacotemporal@1.0.0"}
    stages, capabilities = load_catalogs(OFFICIAL)
    return plan.build_plan(request, stages, capabilities)


def test_guided_bounded_search_ranking_uncertainty_reproducible() -> None:
    request = _json(SEARCH / "examples/scene-search-request.example.json")
    profile = _json(SEARCH / "examples/source-search-profile.example.json")
    found, calls = _search(request, profile)
    # area and epoch: the CBERS-4A covers foto-a at step 0; foto-b, which excludes it,
    # takes the Landsat TM nearest its epoch (1985), not the clearer 1999 one
    photos = {p["photo_id"]: p for p in found["photos"]}
    assert (photos["foto-a"]["covered_by"], photos["foto-b"]["covered_by"]) == (
        ["cbers-2021"],
        ["tm-1985"],
    )
    assert photos["foto-c"]["status"] == "refused"  # no area: never guessed
    # explained ranking: every ranked scene says what made its score, or why it was left
    ranked = {r["scene_id"]: r for step in found["steps"] for r in step["ranked"]}
    tm = ranked["tm-1985"]
    assert set(tm["contributions"]) == {"coverage", "cloud", "epoch", "resolution", "source"}
    weights = profile["weights"]
    mean = sum(weights[k] * v for k, v in tm["contributions"].items()) / sum(weights.values())
    assert tm["score"] == pytest.approx(mean, abs=1e-6)
    assert ranked["tm-1999"]["score"] < tm["score"]
    # bounded expansion: the steps stop when covered, the sources asked are the steps'
    assert found["stop"] == "covered" and len(found["steps"]) == 2
    assert calls == ["cbers4a-wpm-pan", "landsat-tm", "spot-pan"]
    assert all(found["used"][k] <= v for k, v in found["budget"].items())
    tight = copy.deepcopy(profile)
    tight["budget"]["queries"] = 1
    assert _search(request, tight)[0]["stop"] == "budget_queries"
    # uncertainty: the area grows by the photo's uncertainty times the step's growth; a
    # scene exactly over the area covers a photo with none, and no longer with 10 km
    grown = copy.deepcopy(profile)
    grown["steps"][0]["aoi_growth"] = 1.0
    exact = copy.deepcopy(request)
    exact["photos"] = [exact["photos"][0] | {"uncertainty_m": 0.0}]
    w, s, e, n = exact["photos"][0]["area"]["bounds"]
    fit = [{**CATALOGUE[0], "footprint": [[w, s], [e, s], [e, n], [w, n], [w, s]]}]
    assert _search(exact, grown, fit)[0]["stop"] == "covered"
    exact["photos"][0]["uncertainty_m"] = 10_000.0
    assert _search(exact, grown, fit)[0]["photos"][0]["status"] == "partial"
    # reproducible: the same inputs give the same document, read back from its answers
    assert _search(request, profile)[0] == found
    assert sc.parse_reference_search(json.loads(json.dumps(found)), request, profile) == found
    # persisted in the ProcessingPlan: the search's request and profile, and the recipes
    recipes = _json(RECIPES)
    document = _plan(found, recipes)
    jsonschema.validate(document, _json(PLAN_SCHEMA))
    assert document["schema_version"] == "2.3.0"
    assert document["capabilities"][0] == "busca-espacotemporal@1.0.0"
    assert document["budgets"]["network"] is True
    assert document["profiles"]["scene_search_profile"] == found["profile"]["sha256"]
    assert document["profiles"]["scene_search_request"] == found["request_sha256"]
    assert document["profiles"]["reference_recipes"] == digest(recipes)
    assert plan.parse_plan(document).document == document


def test_without_network_or_pinned_profile_the_scene_search_is_not_eligible() -> None:
    request = _json(PLANNING / "examples/plan-request.example.json")
    request["context"]["evidence"].append("approximate_location")
    request["choices"] = {"reference_search": "busca-espacotemporal@1.0.0"}
    stages, capabilities = load_catalogs(OFFICIAL)
    with pytest.raises(catalog.PlanError, match="profile_not_pinned"):
        plan.build_plan(request, stages, capabilities)


def test_a_stored_2_1_0_plan_is_still_read() -> None:
    """2.2.0 only adds profile kinds (ADR-068 D8): a plan stored as 2.1.0 is read, and it
    may not use the new kinds."""
    document = _json(PLANNING / "examples/processing-plan.example.json")
    document["schema_version"] = "2.1.0"
    document["profiles"].pop("acquisition_policy")  # 2.3.0 (EPIC-060)
    document["digest"] = plan.content_digest(document)
    assert plan.parse_plan(document).document["schema_version"] == "2.1.0"
    document["profiles"]["scene_search_profile"] = "0" * 64
    document["digest"] = plan.content_digest(document)
    with pytest.raises(catalog.PlanError, match="profiles usa só"):
        plan.parse_plan(document)
