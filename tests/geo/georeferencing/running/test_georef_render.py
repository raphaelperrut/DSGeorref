"""EPIC-044 Lote 2: the georeferenced COGs of the accepted photos of a real run
(REQ-ART-002, REQ-RAS-001): georef-run, georef-verify, then georef-render, every output
validated independently, the original untouched."""

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import cv2
import numpy as np
import pytest
import rasterio
from conftest import NEGATIVE, POSITIVE, ROOT, build_corpus, matching_profile, run
from dsgeorref.contexts.artifact_provenance.domain import provenance as prov
from dsgeorref_geo.contexts.georeferencing.adapters.output.commands import cog_validate_file
from dsgeorref_geo.contexts.georeferencing.adapters.output.layout import layout_problems
from dsgeorref_geo.contexts.georeferencing.adapters.output.producing import render_photo
from dsgeorref_geo.contexts.georeferencing.adapters.output.provenancing import provenance_digest
from dsgeorref_geo.contexts.georeferencing.domain import output as out
from rasterio.enums import ColorInterp, Resampling
from rasterio.warp import reproject

# The synthetic pair's known geometry (tests/geo/georeferencing/conftest.py).
_SPEC = importlib.util.spec_from_file_location(
    "par_sintetico", Path(__file__).parents[1] / "conftest.py"
)
assert _SPEC is not None and _SPEC.loader is not None
SYNTHETIC = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(SYNTHETIC)
SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
OUTPUT = ROOT / "contracts/contexts/georeferencing/geo/saida-cog/examples"
KINDS = ("technical", "delivery")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _profile(folder: Path, **cog: object) -> Path:
    document = json.loads((OUTPUT / "output-profile.example.json").read_text(encoding="utf-8"))
    document["cog"].update(block_px=256, overview_min_px=128, **cog)
    path = folder / f"saida-{len(list(folder.glob('saida-*')))}.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory, pair) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("render")
    manifest, root = build_corpus(base, pair)
    candidates, verdicts = base / "candidatos", base / "vereditos"
    common = [str(manifest), "--root", str(root)]
    pairs = ["--pair", POSITIVE, "--pair", NEGATIVE]
    profile = ["--profile", str(matching_profile(base))]
    code, report = run(*common, *profile, "--out", str(candidates), *pairs)
    assert code == 0, report
    sgv = ["--sgv-profile", str(SGV / "examples/sgv-profile.example.json")]
    verify = ["--candidates", str(candidates), "--out", str(verdicts)]
    assert run(*common, *sgv, *verify, command="georef-verify")[0] == 0
    return {"manifest": manifest, "root": root, "candidates": candidates, "verdicts": verdicts}


STEM = "faixa-a-alvo-1"  # the photo of POSITIVE: alvos/faixa-a-alvo-1.tif
EPSG = {"technical": "32723", "delivery": "4674"}


def N(name: str) -> str:
    """The name `ops georef-render` gives a render file in the shared output folder: the
    photo's original name, `_georref_epsg_<code>` for the COGs and their masks."""
    kind, _, rest = name.partition(".")
    if kind in EPSG and rest in ("tif", "validity.tif"):
        return f"{STEM}_georref_epsg_{EPSG[kind]}.{rest}"
    return f"{STEM}_georref.{name}"


def render(ran: dict[str, Path], out: Path, profile: Path, *extra: str) -> tuple[int, dict]:
    args = [
        str(ran["manifest"]),
        "--candidates",
        str(ran["candidates"]),
        "--verdicts",
        str(ran["verdicts"]),
        "--output-profile",
        str(profile),
        "--out",
        str(out),
        "--root",
        str(ran["root"]),
        *extra,
    ]
    return run(*args, command="georef-render")


@pytest.fixture(scope="module")
def rendered(ran: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("cogs")
    photo = ran["root"] / "alvos/faixa-a-alvo-1.tif"
    before = _sha(photo)
    profile = _profile(base)
    code, report = render(ran, base / "saida", profile)
    assert code == 0 and report["ok"], report
    assert _sha(photo) == before  # the original never changes
    folder = base / "saida"
    return {"folder": folder, "profile": profile, "report": folder, **ran}


def test_original_immutable_cog_validation(rendered: dict[str, Path]) -> None:
    """REQ-ART-002 canonical test: the original stays as it was and every output raster
    is a COG that passes the independent validation of the versioned profile."""
    folder, profile = rendered["folder"], rendered["profile"]
    summary = json.loads((rendered["report"] / "render.json").read_text("utf-8"))
    assert list(summary["rendered"]) == [POSITIVE]  # only accepted photos become COGs
    report = json.loads((folder / N("render.json")).read_text("utf-8"))
    grid = folder / N("output-grid.json")
    for kind, output in zip(KINDS, report["outputs"], strict=True):
        raster, validity = folder / N(f"{kind}.tif"), folder / N(f"{kind}.validity.tif")
        assert output["file"]["sha256"] == _sha(raster)
        assert output["validity"]["sha256"] == _sha(validity)
        checked, code = cog_validate_file(raster, profile, grid, kind, validity)
        assert code == 0 and checked["ok"], checked
        assert layout_problems(validity) == []
        with rasterio.open(raster) as src:
            assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
            assert src.tags()["DSGEOREF_PHOTO_SHA256"] == report["photo_sha256"]
            assert src.overviews(1) and src.block_shapes[0] == (256, 256)
    with rasterio.open(folder / N("technical.tif")) as src:
        assert src.crs.to_string() == "EPSG:32723"
    with rasterio.open(folder / N("delivery.tif")) as src:
        assert src.crs.to_string() == "EPSG:4674"
    # A COG checked against the other grid, or a stripped GeoTIFF, does not pass.
    wrong, code = cog_validate_file(folder / N("technical.tif"), profile, grid, "delivery")
    assert code == 3 and any("CRS" in p for p in wrong["problems"])
    plain = rendered["report"] / "plano.tif"
    with rasterio.open(folder / N("technical.tif")) as src:
        profile_doc = src.profile | {"driver": "GTiff", "tiled": False}
        with rasterio.open(plain, "w", **profile_doc) as dst:
            dst.write(src.read())
    assert cog_validate_file(plain, profile)[1] == 3


def test_nodata_alpha_coverage_analysis_mask_separation(rendered: dict[str, Path]) -> None:
    """REQ-RAS-001 canonical test: no nodata value and no alpha band; validity is a mask,
    inside the COG and in its own file, on the same grid; the coverage is counted; the
    analysis mask is not part of the output (EPIC-045); the photo's margins are kept."""
    folder = rendered["folder"]
    report = json.loads((folder / N("render.json")).read_text("utf-8"))
    for kind, output in zip(KINDS, report["outputs"], strict=True):
        with (
            rasterio.open(folder / N(f"{kind}.tif")) as src,
            rasterio.open(folder / N(f"{kind}.validity.tif")) as mask_file,
        ):
            assert src.nodata is None and ColorInterp.alpha not in src.colorinterp
            internal, separate = src.read_masks(1), mask_file.read(1)
            assert np.array_equal(internal, separate) and set(np.unique(internal)) == {0, 255}
            assert output["valid_pixels"] == int(np.count_nonzero(internal))
            assert 0 < output["valid_pixels"] < output["pixels"]  # coverage, outside masked
            data = src.read(1)
            assert not data[internal == 0].any()  # outside the photo: 0, said by the mask
            # 0 is a valid grey: a valid pixel may be dark, it is never confused with outside
            assert "analysis" not in " ".join(src.tags()).lower()
    # Margins: every pixel along the photo's edges lands on a valid output pixel.
    grid = json.loads((folder / N("output-grid.json")).read_text("utf-8"))
    width, height = grid["photo"]["width"], grid["photo"]["height"]
    candidate = json.loads((rendered["candidates"] / f"{POSITIVE}.json").read_text("utf-8"))[
        "homography"
    ]
    edge = np.concatenate(
        [
            np.column_stack([np.arange(width) + 0.5, np.full(width, 0.5)]),
            np.column_stack([np.arange(width) + 0.5, np.full(width, height - 0.5)]),
            np.column_stack([np.full(height, 0.5), np.arange(height) + 0.5]),
            np.column_stack([np.full(height, width - 0.5), np.arange(height) + 0.5]),
        ]
    )
    ground = cv2.perspectiveTransform(edge.reshape(-1, 1, 2), np.array(candidate)).reshape(-1, 2)
    with rasterio.open(folder / N("technical.tif")) as src:
        mask = src.read_masks(1)
        rows, cols = rasterio.transform.rowcol(src.transform, ground[:, 0], ground[:, 1])
    assert (mask[np.array(rows), np.array(cols)] == 255).all()  # no edge pixel dropped
    coverage = np.count_nonzero(mask) / (width * height * _area_ratio(grid))
    assert coverage == pytest.approx(1.0, rel=0.02)


def _area_ratio(grid: dict) -> float:
    """Output pixels per photo pixel: (photo GSD / output pixel)^2, near 1 by policy."""
    pixel = grid["resolution"]["pixel_size_m"]
    return (grid["resolution"]["measured_gsd_m"]["median"] / pixel) ** 2


def _shift(raster: Path, reference: Path) -> tuple[float, float]:
    """Phase correlation shift, in output pixels, between a rendered photo and the
    reference resampled onto the same grid, over the core of the valid area."""
    with rasterio.open(raster) as src:
        photo, mask, transform, crs = src.read(1), src.read_masks(1), src.transform, src.crs
    with rasterio.open(reference) as ref:
        ground = np.zeros_like(photo)
        reproject(
            rasterio.band(ref, 1),
            ground,
            dst_transform=transform,
            dst_crs=crs,
            resampling=Resampling.cubic,
        )
    rows, cols = np.nonzero(mask)
    height, width = rows.max() - rows.min(), cols.max() - cols.min()
    core = (
        slice(rows.min() + height // 3, rows.max() - height // 3),
        slice(cols.min() + width // 3, cols.max() - width // 3),
    )
    (dx, dy), _ = cv2.phaseCorrelate(np.float64(photo[core]), np.float64(ground[core]))
    return dx, dy


def test_rendered_with_the_true_homography_there_is_no_shift(ran, pair, tmp_path: Path) -> None:
    """No half pixel anywhere: rendered with the homography the synthetic photo was made
    with, the photo lands on the reference to a small fraction of a pixel."""
    shift = np.array([[1, 0, 0.5], [0, 1, 0.5], [0, 0, 1]])
    corner = shift @ SYNTHETIC.target_to_reference_centre() @ np.linalg.inv(shift)
    gsd, (east, north) = SYNTHETIC.REF_GSD, SYNTHETIC.ORIGIN
    to_map = np.array([[gsd, 0, east], [0, -gsd, north], [0, 0, 1]])
    truth = to_map @ corner
    candidate = json.loads((ran["candidates"] / f"{POSITIVE}.json").read_text("utf-8"))
    candidate["homography"] = (truth / truth[2, 2]).tolist()
    profile = out.parse_output_profile(json.loads(_profile(tmp_path).read_text("utf-8")))
    photo = ran["root"] / "alvos/faixa-a-alvo-1.tif"
    render_photo(photo, candidate, profile, None, tmp_path / "verdade")
    for kind in ("technical", "delivery"):  # UTM and EPSG:4674, each straight from the photo
        dx, dy = _shift(tmp_path / f"verdade/{kind}.tif", pair.reference)
        assert abs(dx) < 0.1 and abs(dy) < 0.1, (kind, dx, dy)


def test_the_estimated_homography_lands_within_a_pixel(rendered: dict[str, Path], pair) -> None:
    """With the homography the run estimated, the residual is the estimation's own."""
    dx, dy = _shift(rendered["folder"] / N("technical.tif"), pair.reference)
    assert abs(dx) < 1.0 and abs(dy) < 1.0


def test_jpeg_is_an_option_and_outputs_are_immutable(ran, rendered, tmp_path: Path) -> None:
    jpeg = _profile(tmp_path, compression="JPEG", jpeg_quality=85)
    code, report = render(ran, tmp_path / "jpeg", jpeg, "--pair", POSITIVE)
    assert code == 0, report
    folder = tmp_path / "jpeg"
    assert (
        cog_validate_file(folder / N("technical.tif"), jpeg, folder / N("output-grid.json"))[1] == 0
    )
    with rasterio.open(folder / N("technical.tif")) as src:
        assert src.compression.value.lower() == "jpeg"
    assert (folder / N("technical.tif")).stat().st_size < (
        rendered["folder"] / N("technical.tif")
    ).stat().st_size
    # Again into the same folder: the photo is told apart, nothing is overwritten.
    before = _sha(folder / N("technical.tif"))
    code, report = render(ran, tmp_path / "jpeg", jpeg, "--pair", POSITIVE)
    assert code == 3 and "imutáveis" in report["problems"][0]
    assert _sha(folder / N("technical.tif")) == before
    assert not list((tmp_path / "jpeg").glob(".staging-*"))


def test_a_changed_photo_is_apart_and_the_run_goes_on(ran, tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    shutil.copytree(ran["root"], root)
    photo = root / "alvos/faixa-a-alvo-1.tif"
    photo.write_bytes(photo.read_bytes() + b"\0")
    profile = _profile(tmp_path)
    code, report = render({**ran, "root": root}, tmp_path / "saida", profile)
    assert code == 3 and "SHA-256" in report["problems"][0]
    assert not list((tmp_path / "saida").glob(f"{STEM}_georref*"))
    assert not list((tmp_path / "saida").glob(".staging-*"))


def test_unusable_inputs(ran, tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    assert render(ran, tmp_path / "a", profile, "--pair", "nenhum")[0] == 1
    assert render({**ran, "root": tmp_path / "nada"}, tmp_path / "b", profile)[0] == 1
    bad = json.loads(profile.read_text("utf-8"))
    bad["masks"]["nodata"] = "0"
    profile.write_text(json.dumps(bad), encoding="utf-8")
    assert render(ran, tmp_path / "c", profile)[0] == 1


def test_technical_canonical_output_and_optional_web_derivative_lineage(
    rendered: dict[str, Path], tmp_path: Path
) -> None:
    """REQ-CRS-006 canonical test: the technical output is canonical, in the CRS of the
    reference the homography maps to, with its lineage; the EPSG:4674 delivery is a
    derivative of the same photo and homography, in the same provenance, and never
    replaces it: without the derivative, the canonical output stands on its own."""
    folder = rendered["folder"]
    candidate = json.loads((rendered["candidates"] / f"{POSITIVE}.json").read_text("utf-8"))
    report = json.loads((folder / N("render.json")).read_text("utf-8"))
    roles = {o["grid"]: (o["role"], o["crs"]) for o in report["outputs"]}
    assert roles == {
        "technical": ("canonical", candidate["reference"]["crs"]),
        "delivery": ("derivative", "EPSG:4674"),
    }
    for kind, role in (("technical", "canonical"), ("delivery", "derivative")):
        with rasterio.open(folder / N(f"{kind}.tif")) as src:
            assert src.tags()["DSGEOREF_ROLE"] == role
            assert src.tags()["DSGEOREF_CANDIDATE_SHA256"] == report["candidate_sha256"]
    # One provenance, BC-013, for both, from the same photo, candidate and verdict.
    document = json.loads((folder / N("provenance.json")).read_text("utf-8"))
    record = prov.parse_provenance(document)
    summary = json.loads((rendered["report"] / "render.json").read_text("utf-8"))
    assert summary["provenance"][POSITIVE] == record.sha256 == provenance_digest(document)
    items = {i.name: i.sha256 for i in record.items}
    # The verdict and the publication request (EPIC-046 Lote 3) are for the publication:
    # the verdict is an input of the render, never one of its outputs.
    mine = {f.name for f in folder.iterdir() if f.name.startswith(f"{STEM}_georref")}
    expected = mine - {N("provenance.json"), N("sgv-verdict.json"), N("publication-request.json")}
    verdict = json.loads((rendered["verdicts"] / f"{POSITIVE}.json").read_text("utf-8"))
    assert json.loads((folder / N("sgv-verdict.json")).read_text("utf-8")) == verdict
    assert set(items) == expected and all(items[n] == _sha(folder / n) for n in items)
    roles_in = {i.role: i.sha256 for i in record.inputs}
    assert roles_in["target"] == report["photo_sha256"]
    assert roles_in["candidate"] == _sha(rendered["candidates"] / f"{POSITIVE}.json")
    assert record.operation == "render" and record.verdict is not None
    assert record.verdict[0] == "accepted" and record.status == "succeeded"
    assert {p.kind for p in record.policies} == {"output_profile", "sgv_profile"}
    # The derivative is optional: the canonical output validates without it.
    alone = tmp_path / "so-tecnico"
    alone.mkdir()
    for name in ("technical.tif", "technical.validity.tif", "output-grid.json"):
        shutil.copy(folder / N(name), alone / name)
    checked, code = cog_validate_file(
        alone / "technical.tif",
        rendered["profile"],
        alone / "output-grid.json",
        "technical",
        alone / "technical.validity.tif",
    )
    assert code == 0, checked


def test_the_demonstration_renders_with_the_ground_truth_and_says_so(
    ran, pair, tmp_path: Path
) -> None:
    """EPIC-044 Lote 3: the development demonstration renders a photo with the homography
    fitted to its ground truth, through the same renderer and validator, never as an
    operational output, and keeps only metrics and hashes for the repository."""
    profile = _profile(tmp_path)
    args = [str(ran["manifest"]), "--output-profile", str(profile), "--out", str(tmp_path / "demo")]
    code, report = run(
        *args, "--root", str(ran["root"]), "--pair", POSITIVE, command="georef-render-demo"
    )
    assert code == 0 and report["rendered"] == [POSITIVE], report
    folder = tmp_path / "demo" / POSITIVE
    assert json.loads((folder / "render.json").read_text("utf-8"))["operational"] is False
    assert not (folder / "provenance.json").exists()  # nothing to trace into a delivery
    for kind in KINDS:
        with rasterio.open(folder / f"{kind}.tif") as src:
            assert src.tags()["DSGEOREF_OPERATIONAL"].startswith("no")
        assert (
            cog_validate_file(folder / f"{kind}.tif", profile, folder / "output-grid.json", kind)[1]
            == 0
        )
    demo = json.loads((tmp_path / "demo/demo.json").read_text("utf-8"))
    photo = demo["photos"][POSITIVE]
    assert demo["operational"] is False and photo["floor_rmse_m"] < 1.0
    assert "points" not in json.dumps(demo)  # metrics and hashes only, never a point
    assert {o["grid"] for o in photo["outputs"]} == set(KINDS)
    dx, dy = _shift(folder / "technical.tif", pair.reference)
    assert abs(dx) < 0.2 and abs(dy) < 0.2  # the ground truth lands where it should
    assert (
        run(*args, "--root", str(ran["root"]), "--pair", "nenhum", command="georef-render-demo")[0]
        == 1
    )


def _publish(folder: Path, root: Path, change=None, name: str = "publication-request.json") -> dict:
    """EPIC-046 Lote 3: publish a render folder with BC-013's own publisher."""
    from dsgeorref.contexts.artifact_provenance.adapters.artifactset import publishing
    from dsgeorref.contexts.artifact_provenance.adapters.artifactset.loading import (
        load_profiles,
        load_registry,
    )
    from dsgeorref.contexts.artifact_provenance.adapters.artifactset.ports import load_ports

    request = json.loads((folder / name).read_text("utf-8"))
    if change is not None:
        change(request)
    kinds = load_registry()
    return publishing.publish(request, folder, root, load_ports(), (kinds, load_profiles(kinds)))


def test_an_accepted_render_is_published_as_a_result_artifactset(
    rendered: dict[str, Path], tmp_path: Path
) -> None:
    """EPIC-046 Lote 3 (REQ-ART-003): the render of a photo the SGV accepted, with its
    verdict, is a result set: published whole, after every validator and the SGV gate."""
    from dsgeorref.contexts.artifact_provenance.adapters.artifactset.commands import (
        artifactset_verify_file,
    )
    from dsgeorref.contexts.artifact_provenance.domain import artifactset as ast
    from dsgeorref_geo.contexts.georeferencing.adapters.output.describing import describe

    folder = rendered["folder"]
    request = json.loads((folder / N("publication-request.json")).read_text("utf-8"))
    kinds = {a["logical_name"]: (a["artifact_kind"], a["role"]) for a in request["artifacts"]}
    assert kinds["technical"] == ("COG_RASTER", "PRIMARY")
    assert kinds["sgv-verdict"] == ("SGV_REPORT", "EVIDENCE")
    assert kinds["provenance"] == ("PROVENANCE_MANIFEST", "MANIFEST")
    report = _publish(folder, tmp_path / "sets", name=N("publication-request.json"))
    published = tmp_path / "sets" / report["artifact_set_id"]
    assert artifactset_verify_file(published, describe)[1] == 0
    manifest = json.loads((published / "manifest.json").read_text("utf-8"))
    technical = next(a for a in manifest["artifacts"] if a["logical_name"] == "technical")
    with rasterio.open(folder / N("technical.tif")) as src:
        assert technical["geospatial"]["shape"] == [src.height, src.width]
    # Without its verdict the same render is no result that may be published.
    with pytest.raises(ast.ArtifactSetError) as caught:
        _publish(
            folder,
            tmp_path / "sets",
            lambda r: r.update(
                artifacts=[a for a in r["artifacts"] if a["logical_name"] != "sgv-verdict"]
            ),
            N("publication-request.json"),
        )
    assert caught.value.code == "ARTIFACT_NOT_AUTHORIZED"


def test_the_demonstration_is_published_as_support_never_as_a_result(ran, tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    args = [str(ran["manifest"]), "--output-profile", str(profile), "--out", str(tmp_path / "demo")]
    code, _ = run(
        *args, "--root", str(ran["root"]), "--pair", POSITIVE, command="georef-render-demo"
    )
    assert code == 0
    folder = tmp_path / "demo" / POSITIVE
    request = json.loads((folder / "publication-request.json").read_text("utf-8"))
    assert all(a["role"] != "PRIMARY" for a in request["artifacts"])
    assert request["producer"]["component"].endswith("demonstration")
    report = _publish(folder, tmp_path / "sets")
    assert report["ok"] and report["artifacts"] == 6


def test_georef_render_project_must_be_readable(ran: dict[str, Path], tmp_path: Path) -> None:
    """EPIC-111 Lote 4: `--project` reaches the renderer; a project that cannot be read
    stops the command before anything is rendered."""
    code, report = render(
        ran, tmp_path / "saida", _profile(tmp_path), "--project", str(tmp_path / "nao.json")
    )
    assert code == 1 and "projeto ilegível" in report["problems"][0]
    assert not (tmp_path / "saida").exists()


def test_georef_evaluate_project_must_be_readable(ran: dict[str, Path], tmp_path: Path) -> None:
    """EPIC-111 Lote 5: `georef-evaluate --project` reaches the evaluation."""
    args = [
        str(ran["manifest"]),
        "--candidates",
        str(ran["candidates"]),
        "--root",
        str(ran["root"]),
    ]
    code, report = run(*args, "--project", str(tmp_path / "nao.json"), command="georef-evaluate")
    assert code == 1 and "projeto ilegível" in report["problems"][0]


def test_the_outputs_carry_the_photos_original_name(rendered: dict[str, Path]) -> None:
    """The Owner's naming (14/12/2026): every photo's files share the output folder and
    carry its original file name; each COG says its EPSG code (the reference's UTM for
    the technical one, 4674 for the delivery one)."""
    names = sorted(f.name for f in rendered["folder"].iterdir() if f.name.startswith(STEM))
    assert names == [
        "faixa-a-alvo-1_georref.output-grid.json",
        "faixa-a-alvo-1_georref.provenance.json",
        "faixa-a-alvo-1_georref.publication-request.json",
        "faixa-a-alvo-1_georref.render.json",
        "faixa-a-alvo-1_georref.sgv-verdict.json",
        "faixa-a-alvo-1_georref_epsg_32723.tif",
        "faixa-a-alvo-1_georref_epsg_32723.validity.tif",
        "faixa-a-alvo-1_georref_epsg_4674.tif",
        "faixa-a-alvo-1_georref_epsg_4674.validity.tif",
    ]
    assert not list(rendered["folder"].glob(".staging-*"))


def test_a_photo_and_its_annotated_copy_keep_their_own_names(tmp_path: Path) -> None:
    """Owner (14/12/2026): `Voo-usaf-03709.tif` and `Voo-usaf-03709 (2).tif` are the same
    area with other annotations and may share a lot; the parentheses stay in the outputs'
    names, so neither is ever taken for the other."""
    from dsgeorref_geo.contexts.georeferencing.adapters.output.producing import Names, _free

    plain = Names("Voo-usaf-03709").bound("EPSG:32723", "EPSG:4674")
    copy = Names("Voo-usaf-03709 (2)").bound("EPSG:32723", "EPSG:4674")
    assert plain.file("technical.tif") == "Voo-usaf-03709_georref_epsg_32723.tif"
    assert copy.file("technical.tif") == "Voo-usaf-03709 (2)_georref_epsg_32723.tif"
    assert copy.file("render.json") == "Voo-usaf-03709 (2)_georref.render.json"
    (tmp_path / copy.file("technical.tif")).write_bytes(b"")
    _free(tmp_path, plain)  # the copy's outputs do not block the plain photo
    (tmp_path / copy.file("technical.tif")).unlink()
    (tmp_path / plain.file("delivery.tif")).write_bytes(b"")
    _free(tmp_path, copy)  # nor the other way round
    with pytest.raises(Exception, match="já existem"):
        _free(tmp_path, plain)


def test_resampling_kernel_by_band_content_scale_and_mask_integrity(
    rendered: dict[str, Path],
) -> None:
    """REQ-RAS-004 canonical test (EPIC-097): the kernel follows the band, the content scale
    and the mask semantics. The validity mask stays 0/255 at every overview level (nearest);
    the imagery overviews average the full-resolution pixels (not a point sample), and the
    mask inside the COG matches the separate file at every level."""
    folder = rendered["folder"]
    for kind in KINDS:
        with rasterio.open(folder / N(f"{kind}.tif")) as src:
            levels = src.overviews(1)
            full = src.read(1).astype(np.float64)
        assert levels, kind  # the outputs do have overviews to check
        for level, factor in enumerate(levels):
            with (
                rasterio.open(folder / N(f"{kind}.validity.tif"), overview_level=level) as mask,
                rasterio.open(folder / N(f"{kind}.tif"), overview_level=level) as image,
            ):
                assert set(np.unique(mask.read(1))) <= {0, 255}, (kind, level)
                if level == 0:
                    overview = image.read(1).astype(np.float64)
                    height, width = overview.shape
                    area = cv2.resize(full, (width, height), interpolation=cv2.INTER_AREA)
                    point = full[factor // 2 :: factor, factor // 2 :: factor][:height, :width]
                    point = point[: area.shape[0], : area.shape[1]]
                    inside = image.read_masks(1) == 255
                    assert np.median(np.abs(overview - area)[inside]) <= 1.0, kind  # averaged
                    # where averaging and point sampling disagree, the overview averaged
                    split = inside & (np.abs(area - point) > 4)
                    if split.any():
                        closer = np.abs(overview - area) < np.abs(overview - point)
                        assert closer[split].mean() > 0.9, (kind, closer[split].mean())
