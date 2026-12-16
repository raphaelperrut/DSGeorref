"""The reference scene search (EPIC-059 Lote 1, ADR-068 D1 to D6), on a fake catalogue.

foto-a and foto-b lie side by side around 13.4 S, 48.2 W; foto-b already failed against the
CBERS and excludes it; foto-c's location is unknown. The catalogue has one CBERS scene over
both, and for foto-b Landsat TM scenes of 1985 (chosen), 1987 (60% cloud) and 2005 (outside
the epoch margin) and a SPOT scene of 1987 that needs an account."""

import copy
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from dsgeorref_geo.contexts.reference_discovery.domain import scenes as sc

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/busca-espacotemporal"
HEAD = {"search_id": "busca-exemplo", "created_at": "2026-12-16T12:00:00+00:00"}


def example(name: str) -> dict[str, Any]:
    return json.loads((CONTRACT / "examples" / f"{name}.example.json").read_text("utf-8"))


def ring(west: float, south: float, east: float, north: float) -> list[list[float]]:
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def scene(
    scene_id: str,
    source: str,
    date: str,
    cloud: float | None,
    box: Sequence[float],
    availability: str = "available",
    size: int | None = 1_000_000,
) -> dict[str, Any]:
    return {"scene_id": scene_id, "source_id": source, "datetime": date, "cloud": cloud,
            "footprint": ring(*box), "url": f"https://exemplo.invalid/{scene_id}.tif",
            "size_bytes": size, "availability": availability}  # fmt: skip


WIDE = (-48.6, -13.8, -47.9, -13.0)
CATALOGUE = [
    scene("cbers-2021", "cbers4a-wpm-pan", "2021-07-12", 5.0, WIDE),
    scene("tm-1985", "landsat-tm", "1985-08-01", 10.0, WIDE),
    scene("tm-1987", "landsat-tm", "1987-07-20", 60.0, WIDE),
    scene("tm-2005", "landsat-tm", "2005-06-30", 0.0, WIDE),
    scene("spot-1987", "spot-pan", "1987-09-02", 0.0, WIDE, "requires_authorization"),
]


def fake(catalogue: Sequence[dict[str, Any]]) -> tuple[sc.Fetch, list[str]]:
    """Every scene of the source asked whose footprint meets the box; the calls, in order."""
    calls: list[str] = []

    def fetch(source: sc.Source, box: Any, years: Any, cloud: float) -> list[sc.Scene]:
        calls.append(source.source_id)
        found = [sc.parse_scene(s) for s in catalogue if s["source_id"] == source.source_id]
        return [s for s in found if s.footprint[0][0] < box[2] and s.footprint[2][0] > box[0]]

    return fetch, calls


def run(
    request: dict[str, Any] | None = None,
    profile: dict[str, Any] | None = None,
    catalogue: Sequence[dict[str, Any]] = CATALOGUE,
) -> dict[str, Any]:
    fetch, _ = fake(catalogue)
    return sc.result_document(HEAD, request or example("scene-search-request"),
                              profile or example("source-search-profile"), fetch)  # fmt: skip


def test_the_lot_is_covered_step_by_step_with_the_reasons_explained() -> None:
    """D3 to D5: foto-a by the CBERS at step 0; foto-b, which excludes it, by the oldest
    Landsat TM within the epoch at step 1, after the SPOT (needs an account), the cloudy
    1987 scene and the 2005 one (outside the margin) were set aside; foto-c is refused."""
    found = run()
    assert found["stop"] == "covered" and found["chosen"] == ["cbers-2021", "tm-1985"]
    photos = {p["photo_id"]: p for p in found["photos"]}
    assert (photos["foto-a"]["status"], photos["foto-a"]["step"]) == ("covered", 0)
    assert (photos["foto-b"]["status"], photos["foto-b"]["step"]) == ("covered", 1)
    assert photos["foto-b"]["covered_by"] == ["tm-1985"]  # the CBERS does not count for it
    assert (photos["foto-c"]["status"], photos["foto-c"]["reason"]) == (
        "refused",
        "unknown_location",
    )
    step = found["steps"][1]
    assert [q["source_id"] for q in step["queries"]] == ["landsat-tm", "spot-pan"]
    assert step["queries"][0]["years"] == [1939, 1992]
    reasons = {r["scene_id"]: r["reason"] for r in step["ranked"]}
    assert reasons == {"tm-1985": None, "tm-1987": "cloud", "tm-2005": "epoch",
                       "spot-1987": "requires_authorization"}  # fmt: skip
    best = step["ranked"][0]
    assert best["scene_id"] == "spot-1987" and set(best["contributions"]) == {
        "coverage",
        "cloud",
        "epoch",
        "resolution",
        "source",
    }  # the best scored needs an account: it is ranked, never chosen
    assert found["used"] == {"queries": 3, "scenes": 2, "bytes": 2_000_000}


def test_uncertainty_grows_the_area_that_must_be_covered() -> None:
    """A scene exactly over a photo's area covers it with no growth, and no longer once the
    area grows by its uncertainty."""
    request = example("scene-search-request")
    request["photos"] = [request["photos"][0]]
    tight = [scene("cbers-justa", "cbers4a-wpm-pan", "2021-07-12", 0.0,
                   (-48.30, -13.40, -48.15, -13.27))]  # fmt: skip
    assert run(request, catalogue=tight)["stop"] == "covered"
    profile = example("source-search-profile")
    profile["steps"] = [{**profile["steps"][0], "aoi_growth": 10.0}]  # 5 km out of the scene
    found = run(request, profile, tight)
    (photo,) = found["photos"]
    assert photo["status"] == "partial" and 0 < photo["coverage"] < 0.95
    assert found["stop"] == "steps_exhausted"


@pytest.mark.parametrize(
    ("budget", "stop"), [({"queries": 1}, "budget_queries"), ({"scenes": 1}, "budget_scenes")]
)
def test_the_budget_is_never_exceeded(budget: dict[str, int], stop: str) -> None:
    profile = example("source-search-profile")
    profile["budget"] |= budget
    found = run(profile=profile)
    assert found["stop"] == stop
    assert all(found["used"][k] <= v for k, v in budget.items())
    assert [p["status"] for p in found["photos"]] == ["covered", "uncovered", "refused"]


def test_a_scene_too_big_for_the_byte_budget_is_skipped_for_the_next() -> None:
    """The 1984 scene, closer to the epoch, would take the bytes past the budget: it is set
    aside (`budget_bytes`) and the smaller 1985 one is chosen instead."""
    profile = example("source-search-profile")
    profile["budget"]["bytes"] = 1_500_000
    catalogue = [
        CATALOGUE[0],
        scene("tm-1984", "landsat-tm", "1984-07-01", 0.0, WIDE, size=900_000),
        scene("tm-1985", "landsat-tm", "1985-08-01", 10.0, WIDE, size=400_000),
    ]
    found = run(profile=profile, catalogue=catalogue)
    reasons = {r["scene_id"]: r["reason"] for r in found["steps"][1]["ranked"]}
    assert reasons == {"tm-1984": "budget_bytes", "tm-1985": None}
    assert found["chosen"] == ["cbers-2021", "tm-1985"] and found["stop"] == "covered"
    assert found["used"]["bytes"] == 1_400_000


def test_the_search_is_reproducible_and_read_back_from_its_answers() -> None:
    """D6: the same request, profile and answers give the same result; read back, it is
    searched again from the answers it recorded; any change is refused."""
    request, profile = example("scene-search-request"), example("source-search-profile")
    found = run(request, profile)
    assert run(request, profile) == found
    assert sc.parse_reference_search(json.loads(json.dumps(found)), request, profile) == found
    for change in (
        lambda d: d["chosen"].reverse(),
        lambda d: d["scenes"][3].update(cloud=5.0),
        lambda d: d["steps"][1]["ranked"][0].update(score=1.0),
        lambda d: d["photos"][1].update(status="partial"),
        lambda d: d.update(stop="steps_exhausted"),
    ):
        tampered = copy.deepcopy(found)
        change(tampered)
        with pytest.raises(sc.SceneError):
            sc.parse_reference_search(tampered, request, profile)
    other = copy.deepcopy(request)
    other["epoch"] = [1970, 1975]
    with pytest.raises(sc.SceneError, match="pedido"):
        sc.parse_reference_search(found, other, profile)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda p: p["sources"][0].update(access="ftp"), "access"),
        (lambda p: p["steps"][0].update(sources=["nao-existe"]), "sources"),
        (
            lambda p: p["weights"].update(coverage=0, cloud=0, epoch=0, resolution=0, source=0),
            "weights",
        ),
        (lambda p: p["budget"].pop("bytes"), "budget"),
        (lambda p: p.update(steps=[]), "degrau"),
        (lambda p: p["steps"][2].update(aoi_growth=0.5), "encolher"),
    ],
)
def test_a_broken_profile_is_refused(change: Any, problem: str) -> None:
    profile = example("source-search-profile")
    change(profile)
    with pytest.raises(sc.SceneError, match=problem):
        sc.parse_source_profile(profile)


def test_a_broken_request_is_refused() -> None:
    for change in (
        lambda r: r.update(epoch=[1970, 1960]),
        lambda r: r["photos"][0]["area"].update(bounds=[-48.1, -13.4, -48.2, -13.3]),
        lambda r: r["photos"].append(r["photos"][0]),
        lambda r: r["photos"][0].pop("exclude_sources"),
    ):
        request = example("scene-search-request")
        change(request)
        with pytest.raises(sc.SceneError):
            sc.parse_scene_request(request)


def test_the_contract_examples_are_this_search() -> None:
    """The published result is exactly what the domain gives the example request and
    profile on this catalogue, and the schemas take the three documents."""
    import jsonschema

    found = run()
    assert example("reference-search") == found
    for name in ("source-search-profile", "scene-search-request", "reference-search"):
        schema = json.loads((CONTRACT / f"{name}.schema.json").read_text("utf-8"))
        jsonschema.validate(example(name), schema)
    infra = ROOT / "infra/discovery-profiles/busca-espacotemporal-0.1.0.json"
    assert json.loads(infra.read_text("utf-8")) == example("source-search-profile")
