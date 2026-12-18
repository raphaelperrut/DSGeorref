"""EPIC-059 Lote 6a (ADR-068 D11-D15): the bridge record of an old scene to the CBERS-4A,
the recipes 1.1.0 with the bridge's buffer, the SPOT XS source, and the approximate
position of a level 1A scene by its control points."""

import json
import warnings
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.catalogue import (
    CatalogueFetch,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.positioning import (
    position,
)
from dsgeorref_geo.contexts.reference_discovery.domain import scenes as sc
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import bridge as br
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.catalogues import (
    parse_catalogues,
)
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.recipes import parse_recipes
from dsgeorref_geo.contexts.reference_discovery.domain.sources import SourceError, parse_policy
from rasterio.control import GroundControlPoint
from rasterio.errors import NotGeoreferencedWarning
from rasterio.transform import from_origin

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/busca-espacotemporal"
PROFILES = ROOT / "infra/discovery-profiles"
SEARCH = ROOT / "infra/sources/busca-de-cenas"
SHA = "a" * 64
# the corners of the SPOT 1 XS scene 013-018 of 18/07/1988 the Owner downloaded (E:\SPOT)
CORNERS = ((1.5, 1.5, -47.830, -12.714), (3000.5, 1.5, -47.286, -12.798),
           (3000.5, 3000.5, -47.409, -13.328), (1.5, 3000.5, -47.954, -13.243))  # fmt: skip


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _bridge(**changes: Any) -> br.Bridge:
    """The bridge of a SPOT XS scene to the CBERS-4A of the AST-10 (illustrative numbers)."""
    values: dict[str, Any] = {
        "scene_id": "013-018_S1_709-376-0_1988-07-18-13-30-29_HRV-1_X_E2_TT",
        "source_id": "spot-xs",
        "scene": {"file": "013-018_S1_709-376-0_1988-07-18-13-30-29_HRV-1_X_E2_TT.TIF",
                  "sha256": SHA, "position": "gcps"},
        "cbers": {"asset_id": "ast10-cbers4a-20250712", "sha256": "b" * 64, "crs": "EPSG:32723"},
        "window": {"crs": "EPSG:32723", "bounds": [190000.0, 8526000.0, 254000.0, 8596000.0]},
        "buffer_m": 2000.0,
        "matching_profile": {"profile_id": "ia-disk-lightglue-alternativa",
                             "profile_version": "0.3.0", "sha256": "c" * 64},
        "verdict": "accepted",
        "reason": None,
        "homography": [[19.8, 0.4, 190850.0], [-0.5, -20.1, 8595200.0], [0.0, 0.0, 1.0]],
        "shift_m": {"median": 412.3, "max": 655.0},
        "output": {"sha256": "d" * 64, "crs": "EPSG:32723", "gsd_m": 20.0},
        "applied": True,
        "used": True,
        "correction": "cena sem grade: posta pela comparação com a CBERS-4A",
    }  # fmt: skip
    return br.Bridge(**(values | changes))


def test_only_the_sgv_acceptance_makes_a_bridge() -> None:
    assert br.decide("accepted") is None
    assert br.decide("reviewable") == "ponte revisável pelo SGV"
    assert br.decide("rejected") == "ponte rejeitada pelo SGV"
    assert br.decide("not_estimated", "too_few_matches") == "ponte sem estimativa: too_few_matches"
    with pytest.raises(sc.SceneError):
        br.decide("aceita")


def test_the_shift_is_measured_on_a_grid_over_the_scene() -> None:
    points = br.sample(3000, 3000)
    assert len(points) == br.SAMPLE**2 and points[0] == (0.0, 0.0)
    assert points[-1] == (2999.5, 2999.5)
    before = [(x, y) for x, y in points]
    after = [(x + 300.0, y - 400.0) for x, y in points]  # a constant shift of 500 m
    assert br.shift(before, after) == {"median": 500.0, "max": 500.0}
    with pytest.raises(sc.SceneError):
        br.shift(before, after[:-1])


def test_the_bridge_record_is_written_and_read_back() -> None:
    schema = _load(CONTRACT / "reference-bridge.schema.json")
    accepted = _bridge().document()
    jsonschema.validate(accepted, schema)
    assert accepted["accepted"] is True
    assert br.parse_bridge(accepted).document() == accepted
    assert _load(CONTRACT / "examples/reference-bridge.example.json") == accepted
    left = _bridge(verdict="reviewable", reason="ponte revisável pelo SGV", output=None,
                   applied=False, used=False,
                   correction="cena sem grade e comparação não aceita: fica fora")  # fmt: skip
    document = left.document()
    jsonschema.validate(document, schema)
    assert document["accepted"] is False and br.parse_bridge(document) == left
    missing = _bridge(verdict="not_estimated", reason="ponte sem estimativa: too_few_matches",
                      homography=None, shift_m=None, output=None, applied=False, used=False,
                      correction="cena sem grade e comparação não aceita: fica fora")  # fmt: skip
    assert br.parse_bridge(missing.document()) == missing
    for broken in (
        accepted | {"accepted": False},  # the flag does not follow from the verdict
        accepted | {"reason": "outro motivo"},
        accepted | {"output": None},  # an accepted bridge without its warped scene
        document | {"output": accepted["output"]},  # a reviewable one that was warped
        accepted | {"homography": [[1.0, 0.0], [0.0, 1.0]]},
        accepted | {"scene": accepted["scene"] | {"position": "metadata"}},
        accepted | {"schema_version": "2.0.0"},
        accepted | {"applied": False},  # warped but not applied
        document | {"used": True},  # a scene without a grid placed by a refused comparison
        accepted | {"correction": None},
    ):
        with pytest.raises(sc.SceneError):
            br.parse_bridge(broken)


def test_the_correction_is_applied_only_when_the_comparison_shows_it_is_needed() -> None:
    """D21 (17/12/2026): every scene is compared with the CBERS-4A; a scene with a grid is
    corrected only when the SGV accepts and it is more than a pixel off; one without a grid
    always needs it, and without an accepted comparison it is left out."""
    tm = {"median": 14.8, "max": 34.7}  # the TM of the AST-10 run: half a pixel
    assert br.correct("grid", "accepted", tm, 30.0)[:2] == (True, False)
    assert br.correct("grid", "accepted", {"median": 45.0, "max": 60.0}, 30.0)[:2] == (True, True)
    assert br.correct("grid", "reviewable", None, 30.0)[:2] == (True, False)
    assert br.correct("gcps", "accepted", {"median": 4.0, "max": 9.0}, 20.0)[:2] == (True, True)
    used, applied, why = br.correct("gcps", "rejected", None, 20.0)
    assert (used, applied) == (False, False) and "fica fora" in why
    with pytest.raises(sc.SceneError):
        br.correct("metadata", "accepted", tm, 30.0)


def test_a_1_0_0_record_is_still_read() -> None:
    old = {k: v for k, v in _bridge().document().items()
           if k not in ("applied", "used", "correction")} | {"schema_version": "1.0.0"}  # fmt: skip
    jsonschema.validate(old, _load(CONTRACT / "reference-bridge.schema.json"))
    read = br.parse_bridge(old)
    assert read.applied and read.used and read.correction is None
    with pytest.raises(sc.SceneError):
        br.parse_bridge(old | {"applied": True})


def test_the_recipes_declare_the_bridge_buffer_of_each_source() -> None:
    schema = _load(CONTRACT / "reference-recipes.schema.json")
    new = _load(PROFILES / "receitas-de-referencia-0.2.0.json")
    jsonschema.validate(new, schema)
    recipes = parse_recipes(new)
    buffers = {k: r.bridge_buffer_m for k, r in recipes.recipes.items()}
    assert buffers == {"landsat-tm": 500.0, "landsat-mss": 1000.0, "gls1975": 500.0,
                       "spot-pan": 2000.0, "spot-xs": 2000.0}  # fmt: skip
    xs = recipes.recipes["spot-xs"]  # XS1 green and XS2 red of the same file; never XS3
    assert [(b.band, b.weight, b.siblings) for b in xs.bands] == [(1, 0.5, ()), (2, 0.5, ())]
    old = _load(PROFILES / "receitas-de-referencia-0.1.0.json")
    jsonschema.validate(old, schema)
    assert all(r.bridge_buffer_m is None for r in parse_recipes(old).recipes.values())
    without = json.loads(json.dumps(new))
    del without["recipes"][0]["bridge"]  # 1.1.0 always says the buffer
    with pytest.raises(sc.SceneError):
        parse_recipes(without)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(without, schema)


def test_the_spot_xs_source_is_searched_with_the_other_alternatives() -> None:
    profile = sc.parse_source_profile(_load(PROFILES / "busca-espacotemporal-0.2.0.json"))
    xs = profile.source("spot-xs")
    assert (xs.gsd_m, xs.years, xs.access) == (20.0, (1986, 1998), "account")
    assert all("spot-xs" in s.sources for s in profile.steps if "spot-pan" in s.sources)
    catalogues = _load(SEARCH / "catalogos-de-cenas.json")
    jsonschema.validate(catalogues, _load(CONTRACT / "scene-catalogues.schema.json"))
    assert parse_catalogues(catalogues, profile)["spot-xs"].kind == "none"
    older = sc.parse_source_profile(_load(PROFILES / "busca-espacotemporal-0.1.0.json"))
    assert "spot-pan" in parse_catalogues(catalogues, older)  # the 0.1.0 still runs


def _level_1a(path: Path, gcps: bool = True) -> Path:
    """A SPOT XS file as the SWH delivers it at level 1A: no grid, four corner points."""
    points = [GroundControlPoint(row=r, col=c, x=lon, y=lat) for c, r, lon, lat in CORNERS]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rasterio.open(path, "w", driver="GTiff", width=300, height=300, count=3,
                           dtype="uint8") as dst:  # fmt: skip
            dst.write(np.full((3, 300, 300), 50, np.uint8))
            if gcps:
                dst.gcps = (points, "EPSG:4326")
    return path


def test_a_level_1a_scene_is_positioned_by_its_control_points(tmp_path: Path) -> None:
    found = position(_level_1a(tmp_path / "spot.tif"))
    assert found.kind == "gcps" and len(found.gcps) == 4
    assert found.footprint[0] == found.footprint[-1] and len(found.footprint) == 5
    assert set(found.footprint) == {(lon, lat) for *_, lon, lat in CORNERS}
    grid = tmp_path / "grade.tif"
    where = {"crs": "EPSG:32723", "transform": from_origin(200000, 8550000, 20, 20)}
    with rasterio.open(grid, "w", driver="GTiff", width=10, height=10, count=1, dtype="uint8",
                       **where) as dst:  # fmt: skip
        dst.write(np.ones((1, 10, 10), np.uint8))
    assert position(grid).kind == "grid" and position(grid).gcps == ()
    with pytest.raises(SourceError, match="nem pontos de controle"):
        position(_level_1a(tmp_path / "nada.tif", gcps=False))


def test_a_folder_of_level_1a_scenes_answers_the_search(tmp_path: Path) -> None:
    folder = tmp_path / "spot"
    folder.mkdir()
    _level_1a(folder / "cena.tif")
    index = {"schema_version": "1.0.0", "source_id": "spot-xs",
             "scenes": [{"scene_id": "cena", "file": "cena.tif", "datetime": "1988-07-18",
                         "cloud": None}]}  # fmt: skip
    profile = sc.parse_source_profile(_load(PROFILES / "busca-espacotemporal-0.2.0.json"))
    catalogues = parse_catalogues(_load(SEARCH / "catalogos-de-cenas.json"), profile)
    scenes = sc.catalogues.parse_local_scenes(index, "spot-xs")
    policy = parse_policy(_load(SEARCH / "egress-policy.json"))
    fetch = CatalogueFetch(catalogues, {}, {"spot-xs": (folder, scenes)}, policy, tmp_path)
    (found,) = fetch(profile.source("spot-xs"), (-47.9, -13.2, -47.5, -12.9), (1980, 1990), 40.0)
    assert (found.scene_id, found.availability) == ("cena", "available")
    assert set(found.footprint) == {(lon, lat) for *_, lon, lat in CORNERS}
    assert fetch(profile.source("spot-xs"), (-46.0, -12.0, -45.5, -11.5), None, 40.0) == []
