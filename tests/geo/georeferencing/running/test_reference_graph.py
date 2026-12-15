"""EPIC-053 Lote 2: `ops reference-graph`, the intra-batch bootstrap (ADR-063, REQ-REF-001).

Two photos of one strip over a synthetic landscape, overlapping by about two thirds. Photo
A is matched against the whole reference and accepted: a seed. Photo B's window covers
only the narrow band of B that A does not: its direct candidate rests on a third of the
photo and the SGV does not accept it. Against A's rendering, B finds the overlap, gets its
own homography and its own SGV accepts it: B is recovered through A, close to the truth.
"""

import hashlib
import json
import warnings
from pathlib import Path

import cv2
import numpy as np
import pytest
import rasterio
from conftest import CORPUS, graph_run, make_project, matching_profile, run
from dsgeorref_geo.contexts.reference_discovery.domain import graph as g
from rasterio.errors import NotGeoreferencedWarning
from rasterio.transform import from_origin

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
OUTPUT = (
    ROOT / "contracts/contexts/georeferencing/geo/saida-cog/examples/output-profile.example.json"
)
ORIGIN, GSD, SIZE = (200000.0, 8500000.0), 2.0, 1600
PHOTO = (600, 550)
A, B = "faixa-a-par-1", "faixa-a-par-2"
OFFSETS = {"faixa-a-alvo-1": (250.0, 350.0), "faixa-a-alvo-2": (550.0, 350.0)}
GRID = np.array([(x, y) for x in (60, 220, 380, 540) for y in (60, 200, 340, 490)], float)


def world(seed: int = 53) -> np.ndarray:
    rng = np.random.default_rng(seed)
    image = np.zeros((SIZE, SIZE))
    for sigma, weight in ((20, 1.0), (7, 0.6), (3, 0.35)):
        image += weight * cv2.GaussianBlur(rng.standard_normal((SIZE, SIZE)), (0, 0), sigma)
    for _ in range(500):
        x, y = (int(v) for v in rng.integers(0, SIZE, 2))
        axes = tuple(int(v) for v in rng.integers(4, 24, 2))
        cv2.ellipse(image, (x, y), axes, float(rng.uniform(0, 180)), 0, 360, 2.0, -1)
    image = (image - image.min()) / (image.max() - image.min())
    return np.asarray(np.rint(image * 254 + 1), np.uint8)


def to_reference(offset: tuple[float, float]) -> np.ndarray:
    """Photo pixel centre -> reference pixel centre: 12 degrees, 1.25, a little perspective."""
    angle, scale = np.radians(12.0), 1.25
    c, s = scale * np.cos(angle), scale * np.sin(angle)
    return np.array([[c, -s, offset[0]], [s, c, offset[1]], [1.5e-5, -1e-5, 1.0]])


def truth(offset: tuple[float, float], points: np.ndarray) -> np.ndarray:
    shift = np.array([[1, 0, 0.5], [0, 1, 0.5], [0, 0, 1]])
    corner = shift @ to_reference(offset) @ np.linalg.inv(shift)
    ref = cv2.perspectiveTransform(points.reshape(-1, 1, 2), corner).reshape(-1, 2)
    return np.column_stack((ORIGIN[0] + ref[:, 0] * GSD, ORIGIN[1] - ref[:, 1] * GSD))


def _write(path: Path, image: np.ndarray, georeferenced: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    options = {"driver": "GTiff", "width": image.shape[1], "height": image.shape[0]}
    options |= {"count": 1, "dtype": "uint8"}
    if georeferenced:
        options |= {"crs": "EPSG:32723", "transform": from_origin(*ORIGIN, GSD, GSD), "nodata": 0}
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(path, "w", **options) as out,
    ):
        out.write(image, 1)


def _gcp(entry: dict, sha: dict) -> bytes:
    offset = OFFSETS.get(entry["target_asset_id"], OFFSETS["faixa-a-alvo-1"])
    found = truth(offset, GRID)
    return json.dumps(
        {
            "schema_version": "1.0.0",
            "gcp_set_id": entry["gcp_set_id"],
            "target": {
                "asset_id": entry["target_asset_id"],
                "sha256": sha[entry["target_asset_id"]],
                "width": PHOTO[0],
                "height": PHOTO[1],
                "pixel_space": "column_row_from_top_left_corner",
            },
            "reference": {
                "asset_id": entry["reference_asset_id"],
                "sha256": sha[entry["reference_asset_id"]],
                "crs": "EPSG:32723",
                "axis_order": "easting_northing",
                "unit": "metre",
            },
            "method": "manual_homologous",
            "author_role": "owner",
            "created": "2026-12-14",
            "points": [
                {"point_id": i + 1, "target_px": list(GRID[i]), "reference_xy": list(found[i])}
                for i in range(len(GRID))
            ],
        }
    ).encode()


@pytest.fixture(scope="module")
def strip(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("grafo")
    root = base / "corpus"
    land = world()
    document = json.loads((CORPUS / "examples/corpus-manifest.example.json").read_text("utf-8"))
    for asset in document["assets"]:
        path = root / asset["path"]
        if asset["role"] == "reference":
            _write(path, land, georeferenced=True)
        else:
            offset = OFFSETS.get(asset["asset_id"], (300.0, 900.0))
            photo = cv2.warpPerspective(
                land, to_reference(offset), PHOTO, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
            )
            _write(path, np.maximum(photo, 1), georeferenced=False)
            asset["gsd_m"] = 2.5
        data = path.read_bytes()
        asset.update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
    full = [ORIGIN[0], ORIGIN[1] - SIZE * GSD, ORIGIN[0] + SIZE * GSD, ORIGIN[1]]
    band = [ORIGIN[0] + 1050 * GSD, ORIGIN[1] - SIZE * GSD, ORIGIN[0] + 1560 * GSD, ORIGIN[1]]
    for item in document["pairs"]:
        bounds = band if item["pair_id"] == B else full
        item["reference_window"] = {"crs": "EPSG:32723", "bounds": bounds}
    sha = {a["asset_id"]: a["sha256"] for a in document["assets"]}
    for entry in document["gcp_sets"]:
        data = _gcp(entry, sha)
        path = root / entry["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entry.update(sha256=hashlib.sha256(data).hexdigest(), points=len(GRID))
    manifest = base / "manifesto.json"
    manifest.write_text(json.dumps(document), encoding="utf-8")
    profile = matching_profile(base)
    common = [str(manifest), "--root", str(root)]
    candidates, verdicts = base / "candidatos", base / "vereditos"
    pairs = ["--pair", A, "--pair", B, "--pair", "faixa-b-negativo-facil"]
    assert run(*common, "--profile", str(profile), "--out", str(candidates), *pairs)[0] == 0
    sgv = SGV / "examples/sgv-profile.example.json"
    verify = ["--candidates", str(candidates), "--out", str(verdicts), "--sgv-profile", str(sgv)]
    assert run(*common, *verify, command="georef-verify")[0] == 0
    output = json.loads(OUTPUT.read_text("utf-8"))
    output["cog"].update(block_px=256, overview_min_px=128)
    (base / "saida.json").write_text(json.dumps(output), encoding="utf-8")
    return {
        "base": base,
        "manifest": manifest,
        "root": root,
        "candidates": candidates,
        "verdicts": verdicts,
        "profile": profile,
        "sgv": sgv,
        "output": base / "saida.json",
        "project": make_project(base, candidates),
    }


def graph(strip: dict[str, Path], out: Path, *extra: str) -> tuple[int, dict]:
    args = [str(strip["manifest"]), "--candidates", str(strip["candidates"])]
    args += ["--verdicts", str(strip["verdicts"]), "--profile", str(strip["profile"])]
    args += ["--sgv-profile", str(strip["sgv"]), "--output-profile", str(strip["output"])]
    args += ["--out", str(out), "--root", str(strip["root"]), *extra]
    return graph_run(args, strip["project"], rule=False)


def _verdict(strip: dict[str, Path], pair: str) -> str:
    return json.loads((strip["verdicts"] / f"{pair}.json").read_text("utf-8"))["verdict"]


def test_a_photo_the_sgv_did_not_accept_is_recovered_through_its_neighbour(
    strip: dict[str, Path],
) -> None:
    assert _verdict(strip, A) == "accepted" and _verdict(strip, B) != "accepted"  # the scene
    out = strip["base"] / "grafo"
    code, report = graph(strip, out)
    assert code == 0 and report["ok"], report
    assert (report["seeds"], report["dependents"], report["unresolved"]) == (1, 1, 0), report
    assert report["negatives_excluded"] == 1  # a negative pair is no photo of the batch
    assert report["resolution"][B] == {"status": "dependent", "via": A, "reason": None}
    built = g.parse_graph(json.loads((out / "reference-graph.json").read_text("utf-8")))
    edge = next(e for e in built.edges if e.kind == "intra")
    assert edge.chosen and edge.verified and edge.evidence is not None
    assert edge.evidence.verdict == "accepted" and (edge.evidence.coverage_cells or 0) >= 0.5
    candidate = json.loads((out / "tentativas" / f"{B}--{A}.json").read_text("utf-8"))
    assert candidate["candidate_id"] == B and candidate["status"] == "estimated"
    assert (out / "seeds" / A / "technical.tif").is_file()
    matrix = np.asarray(candidate["homography"])
    corners = np.column_stack((GRID + 0.5, np.ones(len(GRID)))) @ matrix.T
    found = corners[:, :2] / corners[:, 2:]
    error = np.hypot(*(found - truth(OFFSETS["faixa-a-alvo-2"], GRID)).T)
    assert float(np.sqrt(np.mean(error**2))) < 10.0  # its own homography, close to the truth


def test_another_matching_profile_than_the_runs_is_refused(
    strip: dict[str, Path], tmp_path: Path
) -> None:
    other = matching_profile(tmp_path, max_features_per_tile=999)
    args = [str(strip["manifest"]), "--candidates", str(strip["candidates"])]
    args += ["--verdicts", str(strip["verdicts"]), "--profile", str(other)]
    args += ["--sgv-profile", str(strip["sgv"]), "--output-profile", str(strip["output"])]
    args += ["--out", str(tmp_path / "g"), "--root", str(strip["root"])]
    code, report = run(*args, command="reference-graph")
    assert code == 1 and "perfil de casamento" in report["problems"][0]


def test_the_ai_matcher_needs_its_pack(strip: dict[str, Path], tmp_path: Path) -> None:
    """With --modelpack the attempts use the run's AI matcher (BC-009 builds it)."""
    code, report = graph(strip, tmp_path / "g", "--modelpack", str(tmp_path / "pack.json"))
    assert code == 1 and "--pack-dir" in report["problems"][0]


@pytest.fixture(scope="module")
def built(strip: dict[str, Path]) -> Path:
    out = strip["base"] / "grafo-base"
    assert graph(strip, out)[0] == 0
    return out


def render(strip: dict[str, Path], out: Path, *extra: str, folders=None) -> tuple[int, dict]:
    candidates, verdicts = folders or (strip["candidates"], strip["verdicts"])
    args = [str(strip["manifest"]), "--candidates", str(candidates), "--verdicts", str(verdicts)]
    args += ["--output-profile", str(strip["output"]), "--out", str(out)]
    args += ["--root", str(strip["root"]), "--pair", A, "--pair", B, *extra]
    return run(*args, command="georef-render")


def test_the_render_takes_the_recovered_photo_through_the_graph(
    strip: dict[str, Path], built: Path, tmp_path: Path
) -> None:
    """Lote 3: without the graph only A becomes a COG; with it, B too, from its chosen
    attempt, and its provenance names the graph and A's candidate."""
    code, alone = render(strip, tmp_path / "sem")
    assert code == 0 and list(alone["rendered"]) == [A] and B in alone["not_rendered"]
    code, report = render(strip, tmp_path / "com", "--graph", str(built))
    assert code == 0 and sorted(report["rendered"]) == sorted([A, B]), report
    assert report["graph"]["dependents"] == {B: A} and report["graph"]["approved"] == []
    provenance = json.loads(
        (tmp_path / "com" / "faixa-a-alvo-2_georref.provenance.json").read_text("utf-8")
    )
    roles = {i["role"]: i["name"] for i in provenance["inputs"]}
    assert roles["reference_graph"] == "reference-graph.json"
    assert roles["seed_candidate"] == f"candidatos/{A}.json"
    assert roles["candidate"] == f"tentativas/{B}--{A}.json"


def _copy(strip: dict[str, Path], tmp_path: Path) -> tuple[Path, Path]:
    import shutil

    candidates = shutil.copytree(strip["candidates"], tmp_path / "candidatos")
    verdicts = shutil.copytree(strip["verdicts"], tmp_path / "vereditos")
    return Path(candidates), Path(verdicts)


def test_a_changed_seed_invalidates_what_leaned_on_it(
    strip: dict[str, Path], built: Path, tmp_path: Path
) -> None:
    """ADR-063 (D7): A's verdict is not the one the graph recorded any more: A's seed and
    B's edge through A are invalidated, the graph is written again naming the old one, and
    the render refuses both photos."""
    check = ["--candidates", str(strip["candidates"]), "--verdicts", str(strip["verdicts"])]
    code, report = run(str(built), *check, command="reference-graph-check")
    assert code == 0 and report["changed"] == {} and report["invalidated"] == []
    folders = _copy(strip, tmp_path)
    path = folders[1] / f"{A}.json"
    verdict = json.loads(path.read_text("utf-8"))
    verdict["evidence_digest"] = "0" * 64
    path.write_text(json.dumps(verdict), encoding="utf-8")
    args = ["--candidates", str(folders[0]), "--verdicts", str(folders[1])]
    code, report = run(
        str(built), *args, "--out", str(tmp_path / "novo"), command="reference-graph-check"
    )
    assert code == 3 and report["changed"] == {A: "verdict_changed"}
    assert sorted(report["invalidated"]) == sorted([f"{A}->ref", f"{B}--{A}"])
    assert report["resolution"][B] == {"status": "unresolved", "via": None, "reason": "invalidated"}
    fresh = g.parse_graph(json.loads((tmp_path / "novo/reference-graph.json").read_text("utf-8")))
    old = json.loads((built / "reference-graph.json").read_text("utf-8"))
    assert fresh.resolution[B]["reason"] == "invalidated" and fresh.graph_id != old["graph_id"]
    code, rendered = render(strip, tmp_path / "r", "--graph", str(built), folders=folders)
    assert rendered["rendered"] == {} and rendered["not_rendered"] == {
        A: "grafo: invalidated",
        B: "grafo: invalidated",
    }


def test_a_person_approves_a_reviewable_photo_as_a_reference(
    strip: dict[str, Path], tmp_path: Path
) -> None:
    """D2 (Owner's note): B is reviewable; a person approves it as a reference. It becomes
    an owner_approved seed, the verdict untouched; an accepted photo cannot be approved."""
    approve = ["--approve", B, "--by", "raphaelperrut", "--reason", "preciosismo na borda"]
    code, report = graph(strip, tmp_path / "aprovado", *approve)
    assert code == 0 and report["seeds"] == 2 and report["attempts"] == 0
    document = json.loads((tmp_path / "aprovado/reference-graph.json").read_text("utf-8"))
    node = next(n for n in document["nodes"] if n["node_id"] == B)
    assert node["verdict"] == "reviewable" and node["approval"]["by"] == "raphaelperrut"
    seed = next(e for e in document["edges"] if e["source"] == B)
    assert seed["kind"] == "seed" and seed["origin"] == "owner_approved"
    code, again = graph(strip, tmp_path / "depois", "--previous", str(tmp_path / "aprovado"))
    assert code == 0 and again["resolution"][B]["status"] == "seed"  # the approval carries
    code, report = graph(strip, tmp_path / "x", "--approve", A, "--by", "r", "--reason", "x")
    assert code == 1 and "só foto revisável" in report["problems"][0]


def test_one_component_is_tried_again(strip: dict[str, Path], built: Path, tmp_path: Path) -> None:
    """D8: --previous with --component redoes only that component; the new graph names the
    earlier one."""
    first = json.loads((built / "reference-graph.json").read_text("utf-8"))
    component = next(c["component_id"] for c in first["components"] if B in c["nodes"])
    out = tmp_path / "de-novo"
    code, report = graph(strip, out, "--previous", str(built), "--component", component)
    assert code == 0 and report["resolution"][B]["status"] == "dependent"
    document = json.loads((out / "reference-graph.json").read_text("utf-8"))
    assert document["previous"]["graph_id"] == first["graph_id"]
    code, report = graph(strip, tmp_path / "y", "--component", component)
    assert code == 1 and "--previous" in report["problems"][0]


def test_the_evaluation_measures_the_recovered_photo(strip: dict[str, Path], built: Path) -> None:
    """Lote 4: georef-evaluate --graph says what the graph made of each photo and measures
    the recovered one's own homography on the ground truth."""
    args = [str(strip["manifest"]), "--candidates", str(strip["candidates"])]
    args += ["--root", str(strip["root"]), "--verdicts", str(strip["verdicts"])]
    code, report = run(*args, "--graph", str(built), command="georef-evaluate")
    assert code == 0, report
    row = next(r for r in report["pairs"] if r["pair_id"] == B)
    assert row["graph"]["status"] == "dependent" and row["graph"]["via"] == A
    assert row["graph_rmse_m"] < 10.0
    summary = report["splits"]["development"]["summary"]["graph"]
    assert (summary["usable_before"], summary["usable_after"], summary["recovered"]) == (1, 2, 1)
    assert summary["median_rmse_m"]["recovered_through_graph"] == row["graph_rmse_m"]
    code, report = run(*args[:5], "--graph", str(built), command="georef-evaluate")
    assert code == 1 and "--verdicts" in report["problems"][0]


def test_the_ast10_graph_benchmark_summaries_follow_from_its_photos() -> None:
    """The recorded benchmark (Owner's run, 14/12/2026) is consistent: each split's summary
    is what graph_summary gives its photos, and no negative pair is in the graph."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.graph_evaluating import (
        graph_summary,
    )

    path = ROOT / "infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-053-grafo.json"
    benchmark = json.loads(path.read_text(encoding="utf-8"))
    for split in benchmark["splits"].values():
        rows = [
            {
                "verdict": p["verdict"],
                "rmse_m": p["direct_rmse_m"],
                "graph_rmse_m": p["graph_rmse_m"],
                "graph": {k: p[k] for k in ("status", "via", "reason", "approved")},
            }
            for p in split["photos"]
        ]
        found = graph_summary(rows)  # EPIC-055 Lote 5 added keys the 053 run did not record
        assert {k: found[k] for k in split["summary"]} == split["summary"]
        assert all("negativo" not in p["pair_id"] for p in split["photos"])
