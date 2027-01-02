"""EPIC-038 Lote 1 (ADR-094): the heat map of the photos of a lot, on what made their GeoTIFFs."""

import json
import shutil

import jsonschema
import numpy as np
import pytest
from conftest import POSITIVE, ROOT, run
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.deforming import PROFILE
from dsgeorref_geo.contexts.geometric_quality.domain import deformation as heat
from dsgeorref_geo.contexts.geometric_quality.domain.deformation.field import Field
from dsgeorref_geo.contexts.geometric_quality.domain.deformation.profile import HeatError
from test_lot_reproduce import STEM
from test_lot_reproduce import lot as lot

CONTRACT = ROOT / "contracts/contexts/geometric_quality/geo/mapa-de-calor"
GATES = [
    {"name": "local_scale_ratio", "value": 1.02, "accept": 1.3, "outcome": "accept"},
    {"name": "side_ratio", "value": 1.2, "accept": 1.08, "outcome": "review"},
    {"name": "inlier_ratio", "value": 0.1, "accept": 0.5, "outcome": "review"},
]


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _profile(**changes):
    return heat.parse_heat_profile(_json(PROFILE) | changes)


def _placing(locate):
    """A photo of 1000 x 1000 px over 2 km, in metres on both sides."""
    return heat.Placing((1000, 1000), (0.0, 0.0, 2000.0, 2000.0), lambda x, y: (x, y), locate)


def _flat(x, y):
    return np.asarray(x) / 2, (2000 - np.asarray(y)) / 2


def _points(shift=0.0, n=20):
    at = np.stack(np.meshgrid(*[np.linspace(50, 1950, n)] * 2), -1).reshape(-1, 2)
    photo = np.c_[_flat(at[:, 0], at[:, 1])]
    return heat.Points(photo + np.array([shift, 0]), at)


def test_a_photo_that_was_only_scaled_has_no_deformation_and_its_error_is_the_one_of_its_points():
    found = heat.measure(_placing(_flat), _points(shift=3.0), _profile())
    assert found.inside.all() and found.gsd_m == pytest.approx(2.0)
    assert np.abs(found.stretch_pct).max() < 1e-6
    assert found.errors_m == pytest.approx(6.0)  # 3 px of 2 m
    assert found.precision_m == pytest.approx(6.0)
    told = heat.summary(found)
    assert (told["precision_p50_m"], told["scale_ratio"], told["points"]) == (6.0, 1.0, 400)
    edge = np.array(heat.outline(_placing(_flat), found))
    assert [edge.min(), edge.max()] == pytest.approx([0, 2000], abs=1e-3)


def test_deformation_summary_heatmap_dense_consistency():
    """REQ-QUAL-005: the summary and the notice say what the cells that are drawn say."""

    def wider_to_the_east(x, y):  # a photo pixel covers up to 1.5 times more ground
        x = np.asarray(x)
        return 1000 * np.log(1 + x / 4000) / np.log(1.5), (2000 - np.asarray(y)) / 2

    placing = _placing(wider_to_the_east)
    half = _points()
    half = heat.Points(half.photo[half.ground[:, 0] < 900], half.ground[half.ground[:, 0] < 900])
    found = heat.measure(placing, half, _profile())
    rows = found.stretch_pct
    assert np.ptp(rows, axis=0).max() < 1e-6 and (np.diff(rows[0]) > 0).all()
    truth = np.sqrt(1 + np.linspace(0, 2000, 65)[1::2] / 4000)
    assert rows[0] == pytest.approx((truth / np.median(truth) - 1) * 100, abs=0.05)
    told = heat.summary(found)
    assert told["stretch_min_pct"] == round(float(rows.min()), 2)
    assert told["stretch_max_pct"] == round(float(rows.max()), 2)
    known = np.isfinite(found.precision_m)
    assert told["cells_without_measure"] == (~known).sum() > 0  # no point near: no measure
    assert told["precision_worst_cell_m"] == round(float(found.precision_m[known].max()), 2)
    # asked for denser, it is the same photo: more cells, and the same numbers
    dense = heat.measure(placing, half, _profile(cells_per_side=128))
    assert dense.inside.size == 16 * found.inside.size
    told_dense = heat.summary(dense)
    for key in ("pixel_m", "scale_ratio", "precision_p50_m", "precision_p95_m"):
        assert told_dense[key] == pytest.approx(told[key], rel=0.02), key
    each = dense.stretch_pct.reshape(32, 4, 32, 4).mean(axis=(1, 3))
    assert each == pytest.approx(rows, abs=0.1)
    # the notice: what the verifier had out of its accept, and the same measure on the product
    assert [f["measure"] for f in heat.flags(found, GATES)] == ["side_ratio", "local_scale_ratio"]
    assert heat.flags(found, [GATES[0] | {"accept": 2.0}]) == []


def test_one_cliff_is_not_a_deformation_of_the_photo():
    stretch = np.zeros((10, 10))
    stretch[0, 0], stretch[9, 9] = -30, 40
    field = Field(stretch, np.full((10, 10), np.nan), np.ones((10, 10), bool), np.zeros(0), 2.0)
    assert heat.flags(field, GATES[:1]) == []
    told = heat.summary(field)
    assert told["stretch_max_pct"] == 40 and told["precision_worst_cell_m"] is None


def test_the_profile_is_the_one_that_was_written():
    jsonschema.validate(_json(PROFILE), _json(CONTRACT / "heat-profile.schema.json"))
    for wrong in (
        {"min_points": 9},
        {"reach_ratio": 0},
        {"cells_per_side": True},
        {"precision_breaks_m": [40, 20]},
        {"schema_version": "9"},
        {"outra": 1},
    ):
        with pytest.raises(HeatError):
            _profile(**wrong)


def _heat(folder, *extra):
    final = folder / "cascata/entrega/final"
    return run(str(folder), "--reports", str(final), *extra, command="lot-heat")


def test_input_output_deformation_profile_and_heatmap(lot, tmp_path):
    """REQ-QUAL-003: the orthophoto is measured on the camera and the terrain that made it: its
    median error is the one the camera was fitted with, not the one of the homography."""
    folder = shutil.copytree(lot[0], tmp_path / "Lote 1")
    final = folder / "cascata/entrega/final"
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    code, report = _heat(folder)
    assert code == 0 and (report["made"], report["kept"]) == (1, 0), report
    path = final / f"{STEM}_georref.deformation.json"
    document = _json(path)
    jsonschema.validate(document, _json(CONTRACT / "lot-deformation.schema.json"))
    assert document["measured_on"] == "orthophoto" and document["photo"] == STEM
    grid, size = document["grid"], document["grid"]["columns"] * document["grid"]["rows"]
    assert len(grid["inside"]) == len(grid["precision_m"]) == len(grid["stretch_pct"]) == size
    assert document["summary"]["cells"] == grid["inside"].count("1") > size / 2
    verdict = _json(final / f"{STEM}_georref.sgv-verdict.json")
    flat = verdict["metrics"]["transfer_error_p50_m"]["value"]
    camera = _json(folder / f"cascata/rodada-0/ia/{POSITIVE}.camera.json")
    told = document["summary"]
    fitted = camera["fit"]["reprojection_px"]["median"] * told["pixel_m"]
    assert told["precision_p50_m"] == pytest.approx(fitted, rel=0.02)
    assert told["precision_p50_m"] != pytest.approx(flat, rel=0.02)
    west, south, east, north = grid["extent"]
    for x, y in document["outline"]:  # the edge is the one of the GeoTIFF
        assert west - 1e-4 < x < east + 1e-4 and south - 1e-4 < y < north + 1e-4
    assert {p: p.read_bytes() for p in before} == before  # no other file is touched

    assert _heat(folder)[1]["kept"] == 1  # the same GeoTIFF and profile: not measured again
    (folder / f"cascata/rodada-0/ia/{POSITIVE}.camera.json").unlink()
    path.unlink()
    code, report = _heat(folder)
    assert code == 3 and "a câmera desta ortofoto" in report["problems"][0] and not path.exists()
    (folder / f"cascata/rodada-0/ia/{POSITIVE}.json").unlink()
    assert "o casamento não está mais" in _heat(folder)[1]["problems"][0]
    assert run(str(folder), "--reports", str(tmp_path), command="lot-heat")[0] == 1


def test_a_photo_without_terrain_is_measured_on_its_homography(lot, tmp_path):
    folder = shutil.copytree(lot[0], tmp_path / "Lote 1")
    path = folder / f"cascata/entrega/final/{STEM}_georref.render.json"
    document = _json(path)
    document["product"] |= {"product": "homography", "camera_pose": None, "dem": None}
    path.write_text(json.dumps(document), encoding="utf-8")
    out = tmp_path / "medidas"
    assert _heat(folder, "--out", str(out))[0] == 0
    told = _json(out / f"{STEM}_georref.deformation.json")
    verdict = _json(folder / f"cascata/entrega/final/{STEM}_georref.sgv-verdict.json")
    assert told["measured_on"] == "homography"
    flat = verdict["metrics"]["transfer_error_p50_m"]["value"]
    assert told["summary"]["precision_p50_m"] == pytest.approx(flat, rel=0.25)
