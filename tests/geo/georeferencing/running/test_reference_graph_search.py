"""EPIC-055 Lote 2: the budgeted neighbour search of `ops reference-graph` (ADR-065,
REQ-DIS-002, REQ-MOS-002).

Four photos over a synthetic landscape. Strip a: A, B and C, each 400 px of reference to
the right of the one before. A is matched against the whole reference and accepted (a
seed). B and C are matched only in a narrow band of their right edge: their own
candidates rest on a corner and the SGV does not accept them. B overlaps A by half; C
overlaps B by half and A barely. D lies below A and its window misses it: it has no
candidate at all. The provisional components put D beside A.

- one hop: B is recovered through A; C, tried against A, is not (B is no reference yet);
  D has nothing to be tried with;
- two hops and the components: C is recovered through B (rendered from the attempt that
  recovered it), and D through A in A's whole area;
- the budget: what it leaves is `not_examined`, and the photo says `budget_exhausted`.
"""

import hashlib
import json
import shutil
import warnings
from dataclasses import replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import rasterio
from conftest import CORPUS, graph_run, make_project, matching_profile, run
from dsgeorref_geo.contexts.georeferencing.adapters.camera.choosing import ProductChooser
from dsgeorref_geo.contexts.reference_discovery.domain import graph as g
from dsgeorref_geo.contexts.reference_discovery.domain import provisional as pc
from rasterio.errors import NotGeoreferencedWarning
from rasterio.transform import from_origin

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
OUTPUT = (
    ROOT / "contracts/contexts/georeferencing/geo/saida-cog/examples/output-profile.example.json"
)
PROFILES = ROOT / "contracts/contexts/reference_discovery/geo/componentes-provisorios/examples"
ORIGIN, GSD, SIZE = (200000.0, 8500000.0), 2.0, 2000
PHOTO = (600, 550)
A, B, C, D = "faixa-a-par-1", "faixa-a-par-2", "faixa-b-par-1", "faixa-b-par-2"
OFFSETS = {
    "faixa-a-alvo-1": (250.0, 350.0),
    "faixa-a-alvo-2": (550.0, 350.0),
    "faixa-b-alvo-1": (850.0, 350.0),
    "faixa-b-alvo-2": (250.0, 600.0),
}
WINDOWS = {  # reference pixels: x0, y0, x1, y1
    A: (0, 0, SIZE, SIZE),
    B: (1050, 0, 1560, SIZE),
    C: (1350, 0, SIZE, SIZE),
    D: (1700, 1700, SIZE, SIZE),
}
GRID = np.array([(x, y) for x in (60, 220, 380, 540) for y in (60, 200, 340, 490)], float)


def world(seed: int = 55) -> np.ndarray:
    rng = np.random.default_rng(seed)
    image = np.zeros((SIZE, SIZE))
    for sigma, weight in ((20, 1.0), (7, 0.6), (3, 0.35)):
        image += weight * cv2.GaussianBlur(rng.standard_normal((SIZE, SIZE)), (0, 0), sigma)
    for _ in range(800):
        x, y = (int(v) for v in rng.integers(0, SIZE, 2))
        axes = tuple(int(v) for v in rng.integers(4, 24, 2))
        cv2.ellipse(image, (x, y), axes, float(rng.uniform(0, 180)), 0, 360, 2.0, -1)
    image = (image - image.min()) / (image.max() - image.min())
    return np.asarray(np.rint(image * 254 + 1), np.uint8)


def to_reference(offset: tuple[float, float]) -> np.ndarray:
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
    found = truth(OFFSETS[entry["target_asset_id"]], GRID)
    target, reference = entry["target_asset_id"], entry["reference_asset_id"]
    return json.dumps(
        {
            "schema_version": "1.0.0",
            "gcp_set_id": entry["gcp_set_id"],
            "target": {
                "asset_id": target,
                "sha256": sha[target],
                "width": PHOTO[0],
                "height": PHOTO[1],
                "pixel_space": "column_row_from_top_left_corner",
            },
            "reference": {
                "asset_id": reference,
                "sha256": sha[reference],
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


def _bounds(window: tuple[int, int, int, int]) -> list[float]:
    x0, y0, x1, y1 = window
    return [ORIGIN[0] + x0 * GSD, ORIGIN[1] - y1 * GSD, ORIGIN[0] + x1 * GSD, ORIGIN[1] - y0 * GSD]


def _corpus(base: Path) -> tuple[Path, Path, dict]:
    root = base / "corpus"
    land = world()
    document = json.loads((CORPUS / "examples/corpus-manifest.example.json").read_text("utf-8"))
    for asset in document["assets"]:
        path = root / asset["path"]
        if asset["role"] == "reference":
            _write(path, land, georeferenced=True)
        else:
            offset = OFFSETS.get(asset["asset_id"], (300.0, 1300.0))
            photo = cv2.warpPerspective(
                land, to_reference(offset), PHOTO, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
            )
            _write(path, np.maximum(photo, 1), georeferenced=False)
            asset["gsd_m"] = 2.5
        data = path.read_bytes()
        asset.update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
    for item in document["pairs"]:
        window = WINDOWS.get(item["pair_id"], WINDOWS[A])
        item["reference_window"] = {"crs": "EPSG:32723", "bounds": _bounds(window)}
    sha = {a["asset_id"]: a["sha256"] for a in document["assets"]}
    for entry in document["gcp_sets"]:
        data = _gcp(entry, sha) if entry["target_asset_id"] in OFFSETS else None
        if data is None:
            continue
        path = root / entry["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entry.update(sha256=hashlib.sha256(data).hexdigest(), points=len(GRID))
    manifest = base / "manifesto.json"
    manifest.write_text(json.dumps(document), encoding="utf-8")
    return manifest, root, document


def _components(base: Path, document: dict, pairs: tuple[tuple[str, str], ...] = ()) -> Path:
    """Provisional components that put D beside A (the margins read the same line and
    consecutive numbers), and the other pairs of target assets given, nothing else."""
    profile = pc.parse_profile(
        json.loads((PROFILES / "provisional-components-profile.example.json").read_text("utf-8"))
    )
    targets = sorted(a["asset_id"] for a in document["assets"] if a["role"] == "target")
    photos = [pc.Photo(t, t, f"{t}.tif") for t in targets]
    clue = pc.Clue("metadata", 1.0, False, "mesma faixa, números seguidos")
    sequence = pc.Clue("sequence", 1.0, False, "números seguidos")
    joined = (("faixa-a-alvo-1", "faixa-b-alvo-2"), *pairs)
    links = [pc.Link(a, b, (clue, sequence)) for a, b in joined]
    head = {
        "components_id": "componentes-teste",
        "created_at": "2026-12-14T00:00:00+00:00",
        "input": {"kind": "manifest"},
        "previous": None,
        "profile_sha256": "0" * 64,
        "budget": {},
    }
    made = pc.components_document(head, profile, photos, links, [])
    path = base / ("componentes" + "-mais" * bool(pairs)) / "provisional-components.json"
    path.parent.mkdir()
    path.write_text(json.dumps(made), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def lot(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("busca")
    manifest, root, document = _corpus(base)
    profile = matching_profile(base)
    common = [str(manifest), "--root", str(root)]
    candidates, verdicts = base / "candidatos", base / "vereditos"
    pairs = [arg for pair in (A, B, C, D) for arg in ("--pair", pair)]
    code, report = run(*common, "--profile", str(profile), "--out", str(candidates), *pairs)
    assert code in (0, 3), report  # D has no candidate: told apart, the rest goes on
    sgv = SGV / "examples/sgv-profile.example.json"
    verify = ["--candidates", str(candidates), "--out", str(verdicts), "--sgv-profile", str(sgv)]
    assert run(*common, *verify, command="georef-verify")[0] in (0, 3)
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
        "components": _components(base, document),
        "components_ac": _components(base, document, (("faixa-a-alvo-1", "faixa-b-alvo-1"),)),
        "project": make_project(base, candidates),
    }


def graph(
    lot: dict[str, Path], out: Path, *extra: str, rule: bool = False, project: bool = True
) -> tuple[int, dict]:
    args = [str(lot["manifest"]), "--candidates", str(lot["candidates"])]
    args += ["--verdicts", str(lot["verdicts"]), "--profile", str(lot["profile"])]
    args += ["--sgv-profile", str(lot["sgv"]), "--output-profile", str(lot["output"])]
    args += ["--out", str(out), "--root", str(lot["root"]), *extra]
    return graph_run(args, lot["project"] if project else None, rule)


@pytest.fixture(scope="module")
def one_hop(lot: dict[str, Path]) -> tuple[Path, dict]:
    out = lot["base"] / "um-salto"
    code, report = graph(lot, out)
    assert code == 0, report
    return out, report


@pytest.fixture(scope="module")
def two_hops(lot: dict[str, Path]) -> tuple[Path, dict]:
    out = lot["base"] / "dois-saltos"
    depth = ["--max-depth", "2", "--mosaic"]  # the second hop only with the mosaic (Owner)
    code, report = graph(lot, out, *depth, "--components", str(lot["components"]))
    assert code == 0, report
    return out, report


def _read(out: Path) -> g.ReferenceGraph:
    return g.parse_graph(json.loads((out / "reference-graph.json").read_text("utf-8")))


def _states(found: g.ReferenceGraph, dependent: str) -> dict[str, tuple[str, str | None]]:
    return {c.node: (c.state, c.reason) for c in found.searches[dependent]}


def _rmse(candidate: dict, asset: str) -> float:
    matrix = np.asarray(candidate["homography"])
    mapped = np.column_stack((GRID + 0.5, np.ones(len(GRID)))) @ matrix.T
    error = np.hypot(*(mapped[:, :2] / mapped[:, 2:] - truth(OFFSETS[asset], GRID)).T)
    return float(np.sqrt(np.mean(error**2)))


def test_the_scene(lot: dict[str, Path]) -> None:
    """A accepted; B and C estimated on a corner and not accepted; D with no candidate."""
    statuses = {}
    for pair in (A, B, C, D):
        candidate = json.loads((lot["candidates"] / f"{pair}.json").read_text("utf-8"))
        verdict = json.loads((lot["verdicts"] / f"{pair}.json").read_text("utf-8"))
        statuses[pair] = (candidate["status"], verdict["verdict"] == "accepted")
    assert statuses == {
        A: ("estimated", True),
        B: ("estimated", False),
        C: ("estimated", False),
        D: ("failed", False),
    }


def test_one_hop_tries_the_seeds_and_says_what_else_it_found(
    one_hop: tuple[Path, dict],
) -> None:
    """max_depth 1 (the default): B is recovered through A. C is tried against A, which
    covers too little of it; B, its real neighbour, is found but is no reference at one
    hop. D has no candidate and no provisional companion: nothing to try."""
    out, report = one_hop
    resolution = report["resolution"]
    assert resolution[B] == {"status": "dependent", "via": A, "reason": None}
    assert resolution[C]["reason"] == "all_neighbours_refused"
    assert resolution[D]["reason"] == "no_candidate"
    found = _read(out)
    assert _states(found, C) == {A: ("tried", None), B: ("incompatible", "not_a_reference")}
    assert _states(found, B)[A] == ("tried", None) and found.searches[D] == ()
    assert found.profile == g.GraphProfile() and {e.hop for e in found.edges} == {1}
    assert report["profile"]["max_depth"] == 1 and report["by_hop"]["1"]["recovered"] == 1
    search = report["search"]
    assert (search["dependents"], search["tried"], search["not_examined"]) == (3, 2, 0)
    assert [w["hop"] for w in search["waves"]] == [1]
    assert search["waves"][0]["attempts"] == report["attempts"] == 2


def test_two_hops_and_the_provisional_components_recover_the_rest(
    lot: dict[str, Path], two_hops: tuple[Path, dict]
) -> None:
    """max_depth 2 with --components: C leans on B, recovered at hop 1 and rendered from
    the attempt that recovered it; D, with no candidate, is matched in A's whole area
    through its provisional companion. Each photo has its own homography, its own SGV."""
    out, report = two_hops
    resolution = report["resolution"]
    assert {k: (v["status"], v["via"]) for k, v in resolution.items()} == {
        A: ("seed", None),
        B: ("dependent", A),
        C: ("dependent", B),
        D: ("dependent", A),
    }
    found = _read(out)
    chosen = {e.source: e for e in found.edges if e.kind == "intra" and e.chosen}
    assert (chosen[B].hop, chosen[C].hop, chosen[D].hop) == (1, 2, 1)
    assert all(e.evidence and e.evidence.verdict == "accepted" for e in chosen.values())
    assert _states(found, D) == {A: ("tried", None)}
    assert next(c for c in found.searches[D]).sources == ("provisional",)
    assert _states(found, C)[A] == ("tried", None) and _states(found, C)[B] == ("tried", None)
    assert _states(found, B)[C] == ("incompatible", "already_resolved")
    assert (out / "apoios" / B / "technical.tif").is_file()
    assert not (out / "seeds" / B).exists()  # B is no seed: it supports at hop 2 only
    for pair, asset in ((C, "faixa-b-alvo-1"), (D, "faixa-b-alvo-2")):
        name = chosen[pair].edge_id
        candidate = json.loads((out / "tentativas" / f"{name}.json").read_text("utf-8"))
        assert _rmse(candidate, asset) < 10.0, pair  # close to the truth, error and all
    assert report["by_hop"]["2"]["recovered"] == 1 and report["by_hop"]["1"]["recovered"] == 2
    waves = report["search"]["waves"]
    assert [(w["hop"], w["recovered"]) for w in waves] == [(1, 2), (2, 1), (None, 0)]
    assert waves[1]["references"] == 2  # B and D, recovered at hop 1


def test_the_budget_leaves_candidates_unexamined_and_says_so(lot: dict[str, Path]) -> None:
    """REQ-DIS-002: with one attempt in all, B takes it; C and D keep their candidates
    `not_examined` (budget_total) and resolve to `budget_exhausted`, never to refused.
    With one attempt alone per photo and two hops (and so the mosaic), C spends its own on
    A at hop 1, and the mosaic, outside that budget, takes B up with A."""
    out = lot["base"] / "orcamento-total"
    components = ["--components", str(lot["components"])]
    code, report = graph(lot, out, "--attempts-total", "1", *components)
    assert code == 0 and report["attempts"] == 1, report
    found = _read(out)
    assert _states(found, C)[A] == ("not_examined", "budget_total")
    assert _states(found, D) == {A: ("not_examined", "budget_total")}
    assert {report["resolution"][p]["reason"] for p in (C, D)} == {"budget_exhausted"}
    assert report["search"]["not_examined"] == 2 and found.profile.attempts_total == 1
    out = lot["base"] / "orcamento-foto"
    code, report = graph(lot, out, "--attempts-per-photo", "1", "--max-depth", "2", "--mosaic")
    assert code == 0, report
    found = _read(out)
    mine = [(e.target, e.mosaic, e.hop) for e in found.edges if e.source == C]
    assert mine == [(A, (), 1), (B, (A,), 2)]  # A alone; then the mosaic, outside that budget
    assert _states(found, C) == {A: ("tried", None), B: ("tried", None)}


def test_the_render_names_what_a_second_hop_leaned_on(
    lot: dict[str, Path], two_hops: tuple[Path, dict], tmp_path: Path
) -> None:
    """A photo recovered at hop 2 renders from its chosen attempt; its provenance names
    the attempt that recovered its support, not the support's rejected candidate."""
    args = [str(lot["manifest"]), "--candidates", str(lot["candidates"])]
    args += ["--verdicts", str(lot["verdicts"]), "--output-profile", str(lot["output"])]
    args += ["--out", str(tmp_path), "--root", str(lot["root"]), "--graph", str(two_hops[0])]
    code, report = run(*args, "--pair", C, "--pair", B, command="georef-render")
    assert code == 0 and sorted(report["rendered"]) == sorted([B, C]), report
    assert report["graph"]["dependents"] == {B: A, C: B}
    provenance = json.loads(
        (tmp_path / "faixa-b-alvo-1_georref.provenance.json").read_text("utf-8")
    )
    roles = {i["role"]: i["name"] for i in provenance["inputs"]}
    assert roles["support_candidate"] == f"tentativas/{B}--{A}.json"
    assert roles["candidate"] == f"tentativas/{C}--{B}.json" and "seed_candidate" not in roles


def test_components_of_another_corpus_are_refused(lot: dict[str, Path], tmp_path: Path) -> None:
    document = json.loads(lot["components"].read_text("utf-8"))
    profile = pc.parse_profile(
        json.loads((PROFILES / "provisional-components-profile.example.json").read_text("utf-8"))
    )
    head = {k: document[k] for k in ("components_id", "created_at", "input", "previous")}
    head |= {"profile_sha256": "0" * 64, "budget": {}}
    photos = [pc.Photo("outra-foto", "outra-foto", "outra-foto.tif")]
    path = tmp_path / "outros.json"
    path.write_text(json.dumps(pc.components_document(head, profile, photos, [], [])), "utf-8")
    code, report = graph(lot, tmp_path / "g", "--components", str(path))
    assert code == 1 and "outro corpus" in report["problems"][0]


def test_a_component_retry_keeps_the_earlier_search(
    lot: dict[str, Path], two_hops: tuple[Path, dict], tmp_path: Path
) -> None:
    """A retry of one component keeps the earlier graph's profile and the searches of the
    photos outside it; asking for another profile is refused."""
    earlier = _read(two_hops[0])
    component = next(c.component_id for c in earlier.components if A in c.nodes)
    retry = ["--previous", str(two_hops[0]), "--component", component]
    code, report = graph(lot, tmp_path / "g", *retry, "--attempts-per-photo", "5")
    assert code == 1 and "perfil de busca" in report["problems"][0]
    code, report = graph(lot, tmp_path / "de-novo", *retry, "--components", str(lot["components"]))
    assert code == 0, report
    again = _read(tmp_path / "de-novo")
    assert again.profile == earlier.profile and set(again.searches) == set(earlier.searches)


APPROVE_B = ["--approve", B, "--by", "raphaelperrut", "--reason", "borda revisável, ok"]


def test_the_mosaic_is_the_last_resort(lot: dict[str, Path], tmp_path: Path) -> None:
    """D4 as the Owner amended it (EPIC-055 Lote 4): each neighbour alone first, the
    georeferenced mosaic only for what still failed. With B approved, A and B are both
    seeds beside C; the provisional link puts A first and one attempt alone is allowed.
    C fails alone against A, B and D (recovered at hop 1 through A, C's provisional
    companion) are left by the budget, and only then C tries the mosaic A+B+D at hop 2,
    outside the budget per photo: one edge naming them all, verified. The photos recovered
    alone never get a mosaic. The render's provenance names the seeds' candidates and
    D's attempt."""
    out = tmp_path / "mosaico"
    args = ["--mosaic", "--max-depth", "2", "--attempts-per-photo", "1"]
    args += ["--components", str(lot["components_ac"])]
    code, report = graph(lot, out, *APPROVE_B, *args)
    assert code == 0, report
    found = _read(out)
    mine = [e for e in found.edges if e.source == C]
    assert [(e.target, e.mosaic, e.state) for e in mine] == [
        (A, (), "refused"),
        (A, (B, D), "verified"),
    ]
    assert mine[1].edge_id == f"{C}--{A}+{B}+{D}" and mine[1].chosen and mine[1].hop == 2
    states = _states(found, C)
    assert (states[A], states[B]) == (("tried", None), ("tried", None))
    assert (out / "mosaicos" / f"{A}+{B}+{D}" / "technical.tif").is_file()
    assert not any(e.mosaic for e in found.edges if e.source != C)
    stage = report["search"]["waves"][-1]
    assert (stage["stage"], stage["attempts"], stage["recovered"]) == ("mosaic", 1, 1)
    candidate = json.loads((out / "tentativas" / f"{mine[1].edge_id}.json").read_text("utf-8"))
    assert _rmse(candidate, "faixa-b-alvo-1") < 10.0
    args = [str(lot["manifest"]), "--candidates", str(lot["candidates"])]
    args += ["--verdicts", str(lot["verdicts"]), "--output-profile", str(lot["output"])]
    args += ["--out", str(tmp_path / "r"), "--root", str(lot["root"]), "--graph", str(out)]
    code, rendered = run(*args, "--pair", C, command="georef-render")
    assert code == 0 and list(rendered["rendered"]) == [C], json.dumps(rendered)[-1500:]
    provenance = json.loads(
        (tmp_path / "r" / "faixa-b-alvo-1_georref.provenance.json").read_text("utf-8")
    )
    seeds = [i["name"] for i in provenance["inputs"] if i["role"] == "seed_candidate"]
    supports = [i["name"] for i in provenance["inputs"] if i["role"] == "support_candidate"]
    assert seeds == [f"candidatos/{A}.json", f"candidatos/{B}.json"]
    assert supports == [f"tentativas/{D}--{A}.json"]


def test_widen_takes_up_what_the_budget_left(lot: dict[str, Path], tmp_path: Path) -> None:
    """Lote 3 (D6): an earlier graph with one attempt in all left C and D unexamined.
    --previous --widen with a larger budget tries them, in a new graph that names the
    earlier one; B's attempt is kept (and copied beside the new graph). Without a larger
    budget, or with nothing left unexamined, --widen is refused."""
    first = tmp_path / "pouco"
    components = ["--components", str(lot["components"])]
    assert graph(lot, first, "--attempts-total", "1", *components)[0] == 0
    code, report = graph(lot, tmp_path / "x", "--previous", str(first), "--widen")
    assert code == 1 and "mais orçamento" in report["problems"][0]
    out = tmp_path / "ampliado"
    code, report = graph(lot, out, "--previous", str(first), "--widen", "--attempts-total", "9")
    assert code == 0, report
    assert report["resolution"][B]["status"] == "dependent"
    assert report["resolution"][D] == {"status": "dependent", "via": A, "reason": None}
    assert report["resolution"][C]["reason"] == "all_neighbours_refused"  # one hop: A only
    found = _read(out)
    old = json.loads((first / "reference-graph.json").read_text("utf-8"))
    assert found.profile.attempts_total == 9
    assert (
        json.loads((out / "reference-graph.json").read_text("utf-8"))["previous"]["graph_id"]
        == old["graph_id"]
    )
    assert _states(found, C)[A] == ("tried", None) and _states(found, D) == {A: ("tried", None)}
    assert (out / "tentativas" / f"{B}--{A}.json").is_file()  # kept, carried
    assert report["search"]["dependents"] == 2  # C and D only: B was not searched again
    code, report = graph(
        lot, tmp_path / "y", "--previous", str(out), "--widen", "--attempts-total", "20"
    )
    assert code == 1 and "não examinada" in report["problems"][0]
    code, report = graph(lot, tmp_path / "z", "--widen")
    assert code == 1 and "--previous" in report["problems"][0]


@pytest.fixture(scope="module")
def project(lot: dict[str, Path]) -> Path:
    return lot["project"]


def test_the_project_renders_the_references_by_its_rule_and_poses_every_attempt(
    lot: dict[str, Path], project: Path, tmp_path: Path
) -> None:
    """Lote 4 (D5): with --project, the seed renders as the product the project's rule
    chooses from the pose next to its candidate; every attempt gets its own camera pose,
    naming its candidate by SHA-256; the graph (1.2.0) records the project; the render
    with the graph chooses a dependent's product from its chosen attempt's pose. Here the
    rule keeps the homography (the run left no gcps.json, so no pose fits): the wiring is
    what is checked; the orthophoto itself is the camera tests' and the benchmark's."""
    out = tmp_path / "projeto"
    code, report = graph(lot, out, "--project", str(project))
    assert code == 0, report
    found = _read(out)
    chooser = ProductChooser(project)
    assert found.project is not None and found.project["sha256"] == _sha(project)
    assert found.project["mirror_sha256"] == chooser.project.mirror_sha256
    seed = json.loads((out / "seeds" / A / "render.json").read_text("utf-8"))["product"]
    expected = chooser.choose(lot["candidates"], A)
    assert (seed["product"], seed["reason"]) == (expected.product, expected.reason)
    for edge in (e for e in found.edges if e.kind == "intra"):
        pose = json.loads((out / "tentativas" / f"{edge.edge_id}.camera.json").read_text("utf-8"))
        assert pose["candidate_sha256"] == _sha(out / "tentativas" / f"{edge.edge_id}.json")
    args = [str(lot["manifest"]), "--candidates", str(lot["candidates"])]
    args += ["--verdicts", str(lot["verdicts"]), "--output-profile", str(lot["output"])]
    args += ["--out", str(tmp_path / "r"), "--root", str(lot["root"]), "--graph", str(out)]
    code, rendered = run(*args, "--pair", B, "--project", str(project), command="georef-render")
    assert code == 0 and list(rendered["rendered"]) == [B], rendered
    made = json.loads((tmp_path / "r" / "faixa-a-alvo-2_georref.render.json").read_text("utf-8"))
    pose = out / "tentativas" / f"{B}--{A}.camera.json"
    assert made["product"]["camera_pose"] == _sha(pose)
    retry = ["--previous", str(out), "--component", found.components[0].component_id]
    code, report = graph(lot, tmp_path / "sem-projeto", *retry, project=False)
    assert code == 1 and "--project" in report["problems"][0]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_evaluation_measures_the_search(
    lot: dict[str, Path], two_hops: tuple[Path, dict]
) -> None:
    """Lote 5 (D7, D9): georef-evaluate --graph says at which hop each photo was recovered
    and the recall of the true neighbours (same strip, true footprints overlapping by 20%
    of the smaller) among the candidates found and tried."""
    args = [str(lot["manifest"]), "--candidates", str(lot["candidates"])]
    args += ["--root", str(lot["root"]), "--verdicts", str(lot["verdicts"])]
    code, report = run(*args, "--graph", str(two_hops[0]), command="georef-evaluate")
    assert code == 0, report
    rows = {r["pair_id"]: r for r in report["pairs"]}
    assert (rows[C]["graph"]["via_hop"], rows[C]["graph"]["mosaic"]) == (2, [])
    assert rows[C]["graph_rmse_m"] < 10.0 and rows[D]["graph"]["via_hop"] == 1
    summaries = [s["summary"]["graph"] for s in report["splits"].values()]
    recovered = [s["recovered_by"] for s in summaries]
    assert sum(r["hop_1"] for r in recovered) == 2 and sum(r["hop_2"] for r in recovered) == 1
    search = [s["search"]["recall"] for s in summaries if s["search"]["recall"]["true_neighbours"]]
    # only A-B are true neighbours: B and C overlap, but strips a and b are told apart
    assert [(s["true_neighbours"], s["found"], s["tried"]) for s in search] == [(1, 1, 1)]
    assert search[0]["recall_found"] == search[0]["recall_tried"] == 1.0
    tried = sum(s["search"]["tried"] for s in summaries)  # candidates tried, not neighbours
    assert tried == two_hops[1]["attempts"]  # one candidate for each attempt alone


def test_the_evaluation_with_the_project_measures_the_rendered_product(
    lot: dict[str, Path], project: Path, tmp_path: Path
) -> None:
    """With --project, a recovered photo's product comes from its chosen attempt's pose,
    and the summary gives the median error of the usable photos as rendered."""
    out = tmp_path / "g"
    assert graph(lot, out, "--project", str(project))[0] == 0
    args = [str(lot["manifest"]), "--candidates", str(lot["candidates"])]
    args += ["--root", str(lot["root"]), "--verdicts", str(lot["verdicts"])]
    code, report = run(
        *args, "--graph", str(out), "--project", str(project), command="georef-evaluate"
    )
    assert code == 0, report
    row = next(r for r in report["pairs"] if r["pair_id"] == B)
    expected = ProductChooser(project).choose(out / "tentativas", f"{B}--{A}")
    assert row["graph_product"] == {"product": expected.product, "reason": expected.reason}
    assert row["graph_product_rmse_m"] == row["graph_rmse_m"]  # the homography, here
    usable = [
        s["summary"]["graph"]["median_rmse_m_usable_as_rendered"] for s in report["splits"].values()
    ]
    assert any(u is not None for u in usable)


def test_the_ast10_search_benchmark_follows_from_its_photos_and_searches() -> None:
    """The recorded benchmark (Owner's runs, 15/12/2026) is consistent: in each split and
    variant, the graph summary is what graph_summary gives its photos (and the orthophoto
    variant recovers no photo worse than its own direct homography), the search summary
    and the recall are what its searches give, the attempts agree with the hops, the
    orthophoto only comes with the project, and no negative pair is in a graph."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.graph_evaluating import (
        graph_summary,
    )

    path = ROOT / "infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-055-busca.json"
    benchmark = json.loads(path.read_text(encoding="utf-8"))
    assert (ROOT / benchmark["commands"]).is_file()  # changed since (Owner, 15/12/2026)
    for variants in benchmark["splits"].values():
        assert list(variants) == ["um-salto", "dois-saltos", "dois-saltos-mosaico", "orto"]
        for name, found in variants.items():
            rows = []
            for p in found["photos"]:
                row = {k: v for k, v in p.items() if k.endswith("_rmse_m") and v is not None}
                row |= {"verdict": p["verdict"], "rmse_m": p["direct_rmse_m"]}
                row["graph"] = {k: p[k] for k in ("status", "via", "reason", "approved")}
                row["graph"] |= {"via_hop": p["via_hop"], "mosaic": p["mosaic"]}
                if p.get("graph_product"):
                    row["graph_product"] = {"product": p["graph_product"]}
                rows.append(row)
            summary = found["summary"]
            computed = graph_summary(rows)
            expected = {k: v for k, v in summary.items() if k != "search"}
            assert {k: computed[k] for k in expected} == expected, name
            # no recovery worse than the photo's own: the rule the Owner set on these numbers
            worse = computed["recovered_worse_than_direct"]
            assert worse == 0 if name == "orto" else True, name
            searches = {
                d: tuple(
                    g.Candidate(
                        c["node"],
                        tuple(c["sources"]),
                        c["score"],
                        c["overlap"],
                        c["state"],
                        c["reason"],
                    )
                    for c in cs
                )
                for d, cs in found["search"].items()
            }
            recall = summary["search"]["recall"]
            assert summary["search"] == {**g.summary(searches), "recall": recall}, name
            assert recall["recall_found"] == round(recall["found"] / recall["true_neighbours"], 4)
            hops = {str(h): sum(a["hop"] == h for a in found["attempts"]) for h in (1, 2)}
            assert all(found["by_hop"][h]["attempts"] == n for h, n in hops.items() if n)
            ortho = (found["project_sha256"] is not None) == (name == "orto")
            assert ortho and found["profile"]["mosaic"] == ("mosaico" in name or name == "orto")
            assert all("negativo" not in p["pair_id"] for p in found["photos"])


def test_the_graph_needs_the_project_and_the_mosaic_comes_with_the_second_hop(
    lot: dict[str, Path], tmp_path: Path
) -> None:
    """Decisions of the Owner (15/12/2026): no graph without the project (only orthophotos
    recover photos), and the mosaic and the second hop together or not at all."""
    code, report = graph(lot, tmp_path / "a", project=False)
    assert code == 1 and "exige --project" in report["problems"][0]
    for alone in (["--mosaic"], ["--max-depth", "2"]):
        code, report = graph(lot, tmp_path / "b", *alone)
        assert code == 1 and "só andam juntos" in report["problems"][0], alone


def test_a_reference_the_rule_leaves_in_the_homography_is_no_reference(
    lot: dict[str, Path], tmp_path: Path
) -> None:
    """The rule for real: on the flat synthetic scene no pose fits, so the rule renders the
    seed A as a homography (~100 m on AST-10, carried into whatever leans on it). A is no
    reference: nothing is attempted and B's candidate says why."""
    out = tmp_path / "regra"
    code, report = graph(lot, out, rule=True)
    assert code == 0 and report["attempts"] == 0, report
    found = _read(out)
    state, reason = _states(found, B)[A]
    assert state == "incompatible" and reason.startswith("not_orthophoto:")
    assert report["resolution"][B]["status"] == "unresolved"


def test_an_attempt_the_sgv_accepts_recovers_nothing_without_its_orthophoto(
    lot: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the references let through, the dependent's own pose decides: B's attempt is
    accepted by its SGV, but no pose fits it, so it would be rendered as the attempt's
    homography, which inherits the seed's error: refused, `not_orthophoto:<reason>`."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.graph_project import (
        Projected,
    )

    monkeypatch.setattr(Projected, "refuses", lambda _self, _pose: None)
    args = [str(lot["manifest"]), "--candidates", str(lot["candidates"])]
    args += ["--verdicts", str(lot["verdicts"]), "--profile", str(lot["profile"])]
    args += ["--sgv-profile", str(lot["sgv"]), "--output-profile", str(lot["output"])]
    args += ["--out", str(tmp_path / "g"), "--root", str(lot["root"])]
    code, report = run(*args, "--project", str(lot["project"]), command="reference-graph")
    assert code == 0, report
    edge = next(e for e in _read(tmp_path / "g").edges if e.edge_id == f"{B}--{A}")
    assert edge.evidence is not None and edge.evidence.verdict == "accepted"
    assert edge.state == "refused" and edge.reason.startswith("not_orthophoto:")
    assert report["resolution"][B]["status"] == "unresolved" and report["verified"] == 0


def _check(lot: dict[str, Path], folder: Path, candidates: Path | None = None) -> tuple[int, dict]:
    args = [str(folder), "--candidates", str(candidates or lot["candidates"])]
    return run(*args, "--verdicts", str(lot["verdicts"]), command="reference-graph-check")


def _forge(folder: Path, edge_id: str, change: Any) -> None:
    """A self-consistent forgery of one attempt: its candidate changed by `change`, the
    verdict and the graph rewritten to name the new candidate, so only what `change` broke
    is left for the audit to find."""
    from dsgeorref_geo.contexts.geometric_quality.domain import sgv

    base = folder / "tentativas" / edge_id
    candidate = json.loads(Path(f"{base}.json").read_text("utf-8"))
    change(candidate)
    Path(f"{base}.json").write_text(json.dumps(candidate), "utf-8")
    verdict = json.loads(Path(f"{base}.verdict.json").read_text("utf-8"))
    verdict["candidate_sha256"] = sgv.digest(candidate)
    Path(f"{base}.verdict.json").write_text(json.dumps(verdict), "utf-8")
    graph_path = folder / "reference-graph.json"
    document = json.loads(graph_path.read_text("utf-8"))
    for edge in document["edges"]:
        if edge["edge_id"] == edge_id:
            edge["evidence"]["candidate_sha256"] = sgv.digest(candidate)
            edge["evidence"]["verdict_sha256"] = sgv.digest(verdict)
            edge["evidence"]["reference_sha256"] = candidate["reference"]["sha256"]
    graph_path.write_text(json.dumps(document), "utf-8")


def test_direct_edge_evidence_and_independent_dependent_sgv(
    lot: dict[str, Path], two_hops: tuple[Path, dict], tmp_path: Path
) -> None:
    """REQ-REF-002 (EPIC-056 Lote 2, ADR-066 D2 and D3): every intra edge rests on direct
    geometric evidence and on the dependent's own SGV, and the graph says so by SHA-256
    down to every input: the dependent's attempt (its candidate, of the dependent photo,
    matched against the render of the photos the edge leans on), the SGV verdict that
    judged that very candidate, the attempt's camera pose and the seeds' poses.
    `reference-graph-check` audits it on disk: as made, it all holds; each way of breaking
    it is found and invalidates the photo and what leans on it."""
    from dsgeorref_geo.contexts.geometric_quality.domain import sgv

    found = _read(two_hops[0])
    seeds = {n.node_id: n for n in found.nodes}
    pose = lot["candidates"] / f"{A}.camera.json"
    assert seeds[A].pose_sha256 == sgv.digest(json.loads(pose.read_text("utf-8")))
    edge = next(e for e in found.edges if e.edge_id == f"{B}--{A}")
    assert edge.evidence is not None and edge.evidence.verdict == "accepted"
    render = two_hops[0] / "seeds" / A / "technical.tif"
    assert edge.evidence.reference_sha256 == _sha(render)
    attempt = json.loads((two_hops[0] / "tentativas" / f"{B}--{A}.json").read_text("utf-8"))
    own = json.loads((lot["candidates"] / f"{B}.json").read_text("utf-8"))
    assert attempt["target"]["sha256"] == own["target"]["sha256"]  # the dependent's own
    code, report = _check(lot, two_hops[0])
    assert code == 0 and report["changed"] == {}, report

    def copy(name: str) -> Path:
        return shutil.copytree(two_hops[0], tmp_path / name)

    def faults(folder: Path, candidates: Path | None = None) -> dict[str, str]:
        code, report = _check(lot, folder, candidates)
        assert code == 3, report
        return report["changed"]

    folder = copy("veredito")
    path = folder / "tentativas" / f"{B}--{A}.verdict.json"
    verdict = json.loads(path.read_text("utf-8"))
    verdict["verdict"] = "rejected"
    path.write_text(json.dumps(verdict), "utf-8")
    assert faults(folder) == {B: "evidence_mismatch:verdict"}
    folder = copy("outra-foto")
    _forge(folder, f"{B}--{A}", lambda c: c["target"].update(sha256="0" * 64))
    assert faults(folder) == {B: "evidence_mismatch:not_the_dependent"}
    folder = copy("outra-referencia")
    _forge(folder, f"{B}--{A}", lambda c: c["reference"].update(sha256="0" * 64))
    assert faults(folder) == {B: "evidence_mismatch:reference"}
    folder = copy("outro-candidato")
    path = folder / "tentativas" / f"{B}--{A}.verdict.json"
    verdict = json.loads(path.read_text("utf-8"))
    verdict["candidate_sha256"] = "0" * 64
    path.write_text(json.dumps(verdict), "utf-8")
    document = json.loads((folder / "reference-graph.json").read_text("utf-8"))
    for raw in document["edges"]:
        if raw["edge_id"] == f"{B}--{A}":
            raw["evidence"]["verdict_sha256"] = sgv.digest(verdict)
    (folder / "reference-graph.json").write_text(json.dumps(document), "utf-8")
    assert faults(folder) == {B: "evidence_mismatch:verdict_of_another_candidate"}
    code, report = _check(lot, folder)
    assert {f"{B}--{A}", f"{C}--{B}"} <= set(report["invalidated"])  # and what leaned on B
    candidates = shutil.copytree(lot["candidates"], tmp_path / "candidatos")
    moved = json.loads((candidates / f"{A}.camera.json").read_text("utf-8"))
    moved["candidate_sha256"] = "1" * 64
    (candidates / f"{A}.camera.json").write_text(json.dumps(moved), "utf-8")
    assert faults(copy("pose"), candidates) == {A: "pose_changed"}


def test_a_retry_follows_the_state_machine(
    lot: dict[str, Path], two_hops: tuple[Path, dict], tmp_path: Path
) -> None:
    """D1 at the command: a component retry and a full new attempt pass the edges' state
    machine against the earlier graph (the domain's tests break it on purpose)."""
    earlier = _read(two_hops[0])
    component = next(c.component_id for c in earlier.components if A in c.nodes)
    common = ["--components", str(lot["components"]), "--max-depth", "2", "--mosaic"]
    previous = ["--previous", str(two_hops[0])]
    code, report = graph(lot, tmp_path / "c", *previous, "--component", component)
    assert code == 0, report
    code, report = graph(lot, tmp_path / "t", *previous, *common)
    assert code == 0, report


def _sensitivity(
    lot: dict[str, Path], folder: Path, profile: Path, *extra: str
) -> tuple[int, dict]:
    args = [str(folder), "--candidates", str(lot["candidates"]), "--verdicts", str(lot["verdicts"])]
    return run(*args, "--profile", str(profile), *extra, command="reference-graph-sensitivity")


def test_the_sensitivity_command_finds_what_the_strip_rests_on(
    lot: dict[str, Path], two_hops: tuple[Path, dict], tmp_path: Path
) -> None:
    """EPIC-056 Lote 3 (ADR-066 D5, REQ-RMV-003): A is the seed everything leans on; B holds
    up C at hop 2; each dependent has one verified attempt, so its edge is a single
    support. With no alternative nothing is split and nothing is written."""
    import jsonschema

    contract = ROOT / "contracts/contexts/reference_discovery/geo/grafo-de-referencias"
    profile = ROOT / "infra/discovery-profiles/sensibilidade-do-grafo-0.1.0.json"
    schema = json.loads((contract / "graph-sensitivity-profile.schema.json").read_text("utf-8"))
    jsonschema.validate(json.loads(profile.read_text("utf-8")), schema)
    code, report = _sensitivity(lot, two_hops[0], profile, "--out", str(tmp_path / "novo"))
    assert code == 0 and report["ok"] and report["inconsistent"] == [], report
    schema = json.loads((contract / "reference-graph-sensitivity.schema.json").read_text("utf-8"))
    jsonschema.validate(report, schema)
    (found,) = report["components"].values()
    leverage = {a["node"]: a["leverage"] for a in found["articulations"]}
    assert leverage == {A: 3, B: 1}
    bridges = {b["dependent"]: (b["leverage"], b["single_support"]) for b in found["bridges"]}
    assert bridges == {B: (2, True), D: (1, True), C: (1, True)}
    assert found["alternatives"] == [] and not (tmp_path / "novo").exists()
    broken = tmp_path / "perfil.json"
    broken.write_text(json.dumps({"schema_version": "1.0.0"}), encoding="utf-8")
    assert _sensitivity(lot, two_hops[0], broken)[0] == 1


def test_the_divergence_of_two_attempts_is_measured_on_the_map(
    two_hops: tuple[Path, dict], tmp_path: Path
) -> None:
    """D5: where two attempts put the same points of the photo, without ground truth; an
    attempt moved 120 m east diverges by 120 m; one that cannot be read, by None."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import graph_sensitivity as gs

    found = _read(two_hops[0])
    edge = next(e for e in found.edges if e.edge_id == f"{B}--{A}")
    (tmp_path / "tentativas").mkdir()
    candidate = json.loads((two_hops[0] / "tentativas" / f"{edge.edge_id}.json").read_text("utf-8"))
    (tmp_path / "tentativas" / f"{edge.edge_id}.json").write_text(json.dumps(candidate))
    h = np.asarray(candidate["homography"], float)
    candidate["homography"] = (np.array([[1, 0, 120], [0, 1, 0], [0, 0, 1]]) @ h).tolist()
    moved = replace(edge, edge_id=f"{edge.edge_id}-movida")
    (tmp_path / "tentativas" / f"{moved.edge_id}.json").write_text(json.dumps(candidate))
    assert gs.divergence(tmp_path, [edge, edge], 5) == 0.0
    assert gs.divergence(tmp_path, [edge, moved], 5) == pytest.approx(120.0, abs=0.1)
    assert gs.divergence(tmp_path, [edge, replace(edge, edge_id="nenhuma")], 5) is None


@pytest.fixture(scope="module")
def alternatives(lot: dict[str, Path]) -> Path:
    """With B approved, C is verified against B (chosen) and refused against A. The attempt
    against A is forged into a verified alternative 120 m east of the one against B,
    consistently (candidate, verdict, graph), so only the contradiction is left."""
    from dsgeorref_geo.contexts.geometric_quality.domain import sgv

    out = lot["base"] / "alternativas"
    assert graph(lot, out, *APPROVE_B)[0] == 0
    good = json.loads((out / "tentativas" / f"{C}--{B}.json").read_text("utf-8"))
    shift = np.array([[1, 0, 120], [0, 1, 0], [0, 0, 1]], float)

    def east(candidate: dict) -> None:
        candidate["homography"] = (shift @ np.asarray(good["homography"], float)).tolist()

    _forge(out, f"{C}--{A}", east)
    path = out / "tentativas" / f"{C}--{A}.verdict.json"
    verdict = json.loads(path.read_text("utf-8"))
    verdict |= {"verdict": "accepted", "failure_class": None}
    path.write_text(json.dumps(verdict), "utf-8")
    document = json.loads((out / "reference-graph.json").read_text("utf-8"))
    found = g.parse_graph(document)
    accepted = {"state": "verified", "reason": "sgv_accepted"}
    edges = [
        replace(e, **accepted, evidence=replace(e.evidence, verdict="accepted",
                                                verdict_sha256=sgv.digest(verdict)))
        if e.edge_id == f"{C}--{A}" and e.evidence is not None else e
        for e in found.edges
    ]  # fmt: skip
    head = {k: document[k] for k in ("graph_id", "created_at", "run", "previous")}
    fresh = g.graph_document(head, found.profile, found.nodes, edges, found.diagnostics,
                             found.searches)  # fmt: skip
    (out / "reference-graph.json").write_text(json.dumps(fresh), "utf-8")
    return out


def _evaluate(lot: dict[str, Path], folder: Path) -> dict:
    args = [str(lot["manifest"]), "--candidates", str(lot["candidates"])]
    args += ["--root", str(lot["root"]), "--verdicts", str(lot["verdicts"])]
    code, report = run(*args, "--graph", str(folder), command="georef-evaluate")
    assert code == 0, report
    return report


def test_contradicting_alternatives_are_measured_split_and_evaluated(
    lot: dict[str, Path], alternatives: Path, tmp_path: Path
) -> None:
    """EPIC-056 Lote 4 (ADR-066 D5, D6, D8): the evaluation gives each verified attempt of C
    its error on the ground truth and their true spread (about 120 m); the sensitivity
    measures the same divergence without ground truth, finds C inconsistent and, with --out,
    splits it off; evaluated, the split graph leaves C unresolved and keeps the rest."""
    report = _evaluate(lot, alternatives)
    row = next(r for r in report["pairs"] if r["pair_id"] == C)
    attempts = {a["edge_id"]: a for a in row["graph_alternatives"]}
    assert set(attempts) == {f"{C}--{A}", f"{C}--{B}"} and attempts[f"{C}--{B}"]["chosen"]
    assert row["graph_rmse_m"] == attempts[f"{C}--{B}"]["rmse_m"]
    spreads = [s["summary"]["graph"]["alternatives"] for s in report["splits"].values()]
    (mine,) = [s for s in spreads if s["dependents"]]
    assert list(mine["true_spread_m"]) == [C]  # only the dependents with alternatives
    assert mine["true_spread_m"][C] == pytest.approx(120.0, abs=15.0)

    profile = ROOT / "infra/discovery-profiles/sensibilidade-do-grafo-0.1.0.json"
    code, found = _sensitivity(lot, alternatives, profile, "--out", str(tmp_path / "dividido"))
    assert code == 3 and found["inconsistent"] == [C] and found["changed"] == {}, found
    (mine,) = [c for c in found["components"].values() if c["alternatives"]]
    assert mine["alternatives"] == [
        {"dependent": C, "attempts": 2, "divergence_m": pytest.approx(120.0, abs=0.5)}
    ]
    split = _read(tmp_path / "dividido")
    assert split.resolution[C] == {"status": "unresolved", "via": None,
                                   "reason": g.INCONSISTENT}  # fmt: skip
    after = _evaluate(lot, tmp_path / "dividido")
    row = next(r for r in after["pairs"] if r["pair_id"] == C)
    assert row["graph"]["status"] == "unresolved" and "graph_alternatives" not in row
    before = {r["pair_id"]: r["graph"]["status"] for r in report["pairs"] if "graph" in r}
    now = {r["pair_id"]: r["graph"]["status"] for r in after["pairs"] if "graph" in r}
    assert now == {**before, C: "unresolved"}


def test_the_ast10_sensitivity_benchmark_follows_from_its_graphs() -> None:
    """EPIC-056 Lote 4b (ADR-066 D8; Owner's run, 15/12/2026): in each split the recorded
    graph parses (lineage 1.3.0, the project's), the check found nothing to invalidate, the
    sensitivity recorded is what the domain gives that graph with the provisional profile,
    the evaluation summary is what graph_summary gives its photos, and nothing recovered is
    worse than its own direct homography."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import graph_sensitivity as gs
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.graph_evaluating import (
        graph_summary,
    )

    path = ROOT / "infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-056-sensibilidade.json"
    benchmark = json.loads(path.read_text(encoding="utf-8"))
    assert (ROOT / benchmark["commands"]).is_file()
    profile_path = ROOT / benchmark["sensitivity_profile"]["path"]
    profile = gs.parse_profile(json.loads(profile_path.read_text("utf-8")))
    assert profile.provisional  # no alternatives in the AST-10: the limit is not calibrated
    for name, found in benchmark["splits"].items():
        graph = g.parse_graph(found["graph"])
        assert found["graph"]["schema_version"] == "1.3.0" and graph.project is not None, name
        assert found["check"] == {"ok": True, "changed": {}, "invalidated": []}, name
        shaped = g.Graphish(graph.nodes, graph.edges, graph.diagnostics, graph.searches)
        computed = g.analyse(shaped, {}, profile)
        recorded = found["sensitivity"]
        assert computed["components"] == recorded["components"], name
        assert computed["inconsistent"] == recorded["inconsistent"] == [], name
        assert recorded["graph"] is None and not any(
            p["graph_alternatives"] for p in found["photos"]
        )
        rows = []
        for p in found["photos"]:
            row = {k: v for k, v in p.items() if k.endswith("_rmse_m") and v is not None}
            row |= {"pair_id": p["pair_id"], "verdict": p["verdict"], "rmse_m": p["direct_rmse_m"]}
            row["graph"] = {k: p[k] for k in ("status", "via", "reason", "via_hop", "mosaic")}
            row["graph"]["approved"] = False
            if p["graph_product"]:
                row["graph_product"] = {"product": p["graph_product"]}
            rows.append(row)
        summary = graph_summary(rows)
        assert {k: summary[k] for k in found["summary"]} == found["summary"], name
        assert summary["recovered_worse_than_direct"] == 0, name
        resolved = {p["pair_id"] for p in found["photos"] if p["status"] != "unresolved"}
        assert {k for k, v in graph.resolution.items() if v["status"] != "unresolved"} == resolved


@pytest.fixture(scope="module")
def image_results(lot: dict[str, Path]) -> Path:
    """georef-provenance and georef-results of the strip's run (EPIC-030)."""
    folders = ["--candidates", str(lot["candidates"]), "--verdicts", str(lot["verdicts"])]
    provenance = lot["base"] / "proveniencia"
    args = [str(lot["manifest"]), *folders, "--out", str(provenance)]
    assert run(*args, command="georef-provenance")[0] in (0, 3)
    out = lot["base"] / "resultados"
    args = [str(lot["manifest"]), *folders, "--provenance", str(provenance / "provenance")]
    code, report = run(*args, "--out", str(out), "--root", str(lot["root"]),
                       command="georef-results")  # fmt: skip
    assert code in (0, 3), report
    return out / "results.json"


def _lot_results(lot: dict[str, Path], results: Path, out: Path, *extra: str) -> tuple[int, dict]:
    args = [str(lot["manifest"]), "--results", str(results), "--candidates", str(lot["candidates"])]
    args += ["--verdicts", str(lot["verdicts"]), "--out", str(out)]
    return run(*args, *extra, command="lot-results")


def test_the_lot_result_by_component(
    lot: dict[str, Path], one_hop: tuple[Path, dict], image_results: Path, tmp_path: Path
) -> None:
    """EPIC-057 Lote 2 (ADR-067 D1 to D6): with the one-hop graph and the provisional
    components (D beside A), A is usable directly and B through the graph; C, whose
    neighbours refused it, and D, with no candidate, are not. The lot is partially
    succeeded; A's component is partial, B's resolved, C's unresolved. The JSON reads back,
    the CSV gives each photo the commands with the run's folders, the GeoPackage draws both
    layers (D with its component's area) and nothing is written over an earlier result."""
    import csv
    import sqlite3

    import jsonschema
    from dsgeorref.contexts.result_reporting.domain import lot as lr

    out = tmp_path / "lote"
    extra = ["--graph", str(one_hop[0]), "--components", str(lot["components"])]
    code, report = _lot_results(lot, image_results, out, *extra, "--project", str(lot["project"]))
    assert code == 3 and report["status"] == "partially_succeeded", report
    document = json.loads((out / "lot-results.json").read_text("utf-8"))
    assert lr.parse_lot(document) == document
    contract = ROOT / "contracts/contexts/result_reporting/geo/resultados-do-lote"
    jsonschema.validate(document, json.loads((contract / "lot-results.schema.json").read_text()))
    rows = {r["attempt"]: r for r in document["photos"]}
    assert [rows[p]["origin"] for p in (A, B, C, D)] == ["direct", "graph", None, None]
    assert (rows[C]["reason"], rows[D]["reason"]) == ("all_neighbours_refused", "no_candidate")
    assert rows[A]["component_id"] == rows[D]["component_id"]
    states = {c["component_id"]: c["status"] for c in document["components"]}
    assert states == {rows[A]["component_id"]: "partial", rows[B]["component_id"]: "resolved",
                      rows[C]["component_id"]: "unresolved"}  # fmt: skip
    assert document["sources"]["graph"]["graph_id"] == one_hop[1]["graph_id"]
    assert {r["product"] for r in document["photos"] if r["usable"]} <= {"homography", "orthophoto"}
    assert "<GRAFO>" in json.dumps(document)  # the JSON keeps the placeholders
    with (out / "lot-results.csv").open(encoding="utf-8") as file:
        table = {r["attempt"]: r for r in csv.DictReader(file)}
    assert table[C]["component_status"] == "unresolved" and table[A]["commands"] == ""
    assert f"--previous {one_hop[0]} --approve {C}" in table[C]["commands"]
    assert table[D]["next_steps"] == "marginal_metadata; correct_components"
    with sqlite3.connect(out / "lot-results.gpkg") as db:
        drawn = dict(db.execute("SELECT image_id, area FROM fotos").fetchall())
        assert db.execute("SELECT count(*) FROM componentes").fetchone()[0] == 3
        styles = "SELECT f_table_name FROM layer_styles WHERE useAsDefault AND f_table_catalog = ''"
        assert sorted(n for (n,) in db.execute(styles)) == ["componentes", "fotos"]
    image = {p: rows[p]["image_id"] for p in (A, B, C, D)}
    assert drawn == {image[A]: "own", image[B]: "own", image[C]: "own", image[D]: "component"}
    again = _lot_results(lot, image_results, out, *extra)
    assert again[0] == 1 and "já existe" in again[1]["problems"][0]


def test_without_the_graph_only_direct_successes_count(
    lot: dict[str, Path], image_results: Path, tmp_path: Path
) -> None:
    """With only the image results, each photo is a component of its own and only what the
    SGV accepted is usable; a graph of another run is refused."""
    code, report = _lot_results(lot, image_results, tmp_path / "so-direto")
    assert code == 3 and report["summary"]["by_origin"] == {"direct": 1, "approved": 0, "graph": 0}
    assert report["summary"]["components"]["resolved"] == 1
    assert all(c["component_id"].startswith("solo:") for c in report["components"])
    other = tmp_path / "outro-grafo"
    other.mkdir()
    document = json.loads((lot["base"] / "um-salto" / "reference-graph.json").read_text("utf-8"))
    document["nodes"][0]["node_id"] = "par-de-outra-rodada"
    (other / "reference-graph.json").write_text(json.dumps(document), "utf-8")
    code, report = _lot_results(lot, image_results, tmp_path / "x", "--graph", str(other))
    assert code == 1 and not (tmp_path / "x" / "lot-results.json").exists()


def test_independent_components_partial_success_retry_subset(
    lot: dict[str, Path], one_hop: tuple[Path, dict], image_results: Path, tmp_path: Path
) -> None:
    """REQ-BAT-001 (EPIC-057 Lote 3, ADR-067 D3 and D5): the lot is partially succeeded and
    says so per component; the photos to try again are picked by reason (C, whose neighbours
    refused it, and nothing usable); the graph tries again C alone, with the second hop and
    the mosaic, and keeps every other edge as it was; the new lot result names the earlier
    one and says C was recovered and the two usable photos kept. D's component, independent,
    is untouched: still partial, D still without a candidate. A usable photo is never
    redone."""
    components = ["--components", str(lot["components"])]
    first = tmp_path / "lote-1"
    code, report = _lot_results(lot, image_results, first, "--graph", str(one_hop[0]),
                                *components)  # fmt: skip
    assert code == 3 and report["status"] == "partially_succeeded"

    code, subset = run(str(first), "--reason", "all_neighbours_refused", "--graph",
                       str(one_hop[0]), command="lot-retry")  # fmt: skip
    assert code == 0 and [p["attempt"] for p in subset["photos"]] == [C], subset
    assert subset["graph_retry"].endswith(
        f"--previous {one_hop[0]} --photos {C} --out <NOVO_GRAFO>"
    )
    (mosaic,) = [s for s in subset["steps"] if s["action"] == "mosaic"]
    assert f"--photos {C} --max-depth 2 --mosaic" in mosaic["command"]
    assert run(str(first), "--reason", "budget_exhausted", command="lot-retry")[0] == 3

    again = tmp_path / "grafo-2"
    retry = ["--previous", str(one_hop[0]), "--photos", C, "--max-depth", "2", "--mosaic"]
    code, rebuilt = graph(lot, again, *retry)
    assert code == 0, rebuilt
    assert rebuilt["resolution"][C]["status"] == "dependent"
    assert rebuilt["resolution"][D]["reason"] == "no_candidate"
    earlier, now = _read(one_hop[0]), _read(again)
    kept = {e.edge_id: e for e in now.edges if e.source != C}
    assert kept == {e.edge_id: e for e in earlier.edges if e.source != C}  # successes kept
    assert set(now.searches) - {C} <= set(earlier.searches)
    check = run(str(again), "--candidates", str(lot["candidates"]), "--verdicts",
                str(lot["verdicts"]), command="reference-graph-check")  # fmt: skip
    assert check[0] == 0 and check[1]["changed"] == {}, check  # the kept poses came along
    refused = graph(lot, tmp_path / "x", "--previous", str(one_hop[0]), "--photos", B)
    assert refused[0] == 1 and "utilizável" in refused[1]["problems"][0]

    second = tmp_path / "lote-2"
    code, report = _lot_results(lot, image_results, second, "--graph", str(again), *components,
                                "--previous", str(first))  # fmt: skip
    assert code == 3, report  # D is still without a result
    assert report["changes"] == {"recovered": [_image(lot, C)], "lost": [], "kept_usable": 2}
    states = {c["component_id"]: c["status"] for c in report["components"]}
    assert list(states.values()) == ["partial"]  # only D's component is left to resolve
    document = json.loads((second / "lot-results.json").read_text("utf-8"))
    assert document["previous"]["lot_id"] == "lote-1"
    assert document["summary"]["by_origin"] == {"direct": 1, "approved": 0, "graph": 2}


def _image(lot: dict[str, Path], pair_id: str) -> str:
    manifest = json.loads(lot["manifest"].read_text("utf-8"))
    return next(p["target_asset_id"] for p in manifest["pairs"] if p["pair_id"] == pair_id)
