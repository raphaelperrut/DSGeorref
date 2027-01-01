"""EPIC-059 Lote 3: a scene of an alternative source made the reference of a photo by its
recipe (ADR-068 D7) and used in matching: `ops reference-prepare`, then `georef-run` and
`georef-evaluate` on the new pair, against the ground truth carried to the scene's CRS.

The scene is a Landsat TM in two band files (red and its green sibling) made from the
synthetic world of the pair, in UTM zone 23 north (as the USGS publishes it): the same
grid as the reference 10 000 km to the north, so the carried points are known exactly."""

import json
import shutil
import warnings
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pyproj
import pytest
import rasterio
from conftest import CORPUS, POSITIVE, build_corpus, matching_profile, run
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import alternative_manifest as am
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import alternative_references as ar
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import reference_plan as rp
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.positioning import (
    position as scene_position,
)
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import (
    Scene,
    SceneError,
    result_document,
)
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.catalogues import (
    parse_local_scenes,
)
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.recipes import (
    parse_recipes,
    sibling,
)
from rasterio.errors import NotGeoreferencedWarning

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SEARCH = ROOT / "contracts/contexts/reference_discovery/geo/busca-espacotemporal"
PROFILE = ROOT / "infra/discovery-profiles/busca-espacotemporal-0.1.0.json"
RECIPES = ROOT / "infra/discovery-profiles/receitas-de-referencia-0.1.0.json"
MASKS = ROOT / "contracts/contexts/georeferencing/geo/mascara-analitica"
ACQUISITION_POLICY = ROOT / "infra/discovery-profiles/aquisicao-0.1.0.json"
ACQUISITION = ROOT / "contracts/contexts/reference_discovery/geo/aquisicao"
MASK_PROFILE = MASKS / "examples/mask-profile.example.json"
TARGET = "faixa-a-alvo-1"
NEW_PAIR = f"{POSITIVE}-landsat-tm"
NORTH = 10_000_000.0
TM = "LT05_L2SP_221071_19851219_20200918_02_T1"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _lonlat(bounds: tuple[float, float, float, float]) -> list[float]:
    to = pyproj.Transformer.from_crs("EPSG:32723", "EPSG:4326", always_xy=True)
    return [round(v, 6) for v in to.transform_bounds(*bounds)]


def _landsat(folder: Path, reference: Path) -> Path:
    """Red (B3) and green (B2) of a TM scene from the reference's world, UTM 23N."""
    folder.mkdir()
    with rasterio.open(reference) as src:
        world = src.read(1).astype(np.float64)
        profile = src.profile | {"crs": "EPSG:32623", "dtype": "uint16", "nodata": 0}
        t = src.transform
    profile["transform"] = rasterio.Affine(t.a, t.b, t.c, t.d, t.e, t.f - NORTH)
    red = folder / f"{TM}_SR_B3.tif"
    for path, gain in ((red, 40.0), (folder / f"{TM}_SR_B2.tif", 25.0)):
        with rasterio.open(path, "w", **profile) as dst:
            dst.write(np.maximum(world * gain + 7000, 1).astype(np.uint16), 1)
    return red


def _search(
    tmp_path: Path,
    pair: Any,
    red: Path,
    url: str | None = None,
    date: str = "1985-12-19",
    inset: float = 0.0,
    others: tuple[Scene, ...] = (),
) -> tuple[Path, Path]:
    """A search whose only chosen scene is the TM, found at step 1 (the CBERS-4A has
    nothing), `others` seen beside it; the photo's area `inset` metres inside the reference
    (room for a scene placed off)."""
    w, s, e, n = pair.bounds
    area = _lonlat((w + inset, s + inset, e - inset, n - inset))
    request = {
        "schema_version": "1.0.0",
        "lot_id": "lote-teste",
        "epoch": [1964, 1967],
        "photos": [{"photo_id": TARGET, "area": {"kind": "bbox", "bounds": area},
                    "uncertainty_m": 100.0, "exclude_sources": []}],
    }  # fmt: skip
    w, s, e, n = area
    big = ((w - 0.05, s - 0.05), (e + 0.05, s - 0.05), (e + 0.05, n + 0.05), (w - 0.05, n + 0.05))
    scene = Scene(TM, "landsat-tm", f"{date}T00:00:00Z", 10.0, (*big, big[0]),
                  url or str(red), red.stat().st_size, "available")  # fmt: skip

    def fetch(source: Any, *_: Any) -> list[Scene]:
        return [scene, *others] if source.source_id == "landsat-tm" else []

    head = {"search_id": "busca-teste", "created_at": "2026-12-17T00:00:00+00:00"}
    document = result_document(head, request, _load(PROFILE), fetch)
    folder = tmp_path / "busca"
    folder.mkdir()
    (folder / "reference-search.json").write_text(json.dumps(document), encoding="utf-8")
    request_path = tmp_path / "pedido.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    return folder, request_path


def _options(request: Path, manifest: Path, root: Path, **more: Any) -> dict[str, Any]:
    return {
        "request": str(request),
        "profile": str(PROFILE),
        "manifest": str(manifest),
        "recipes": str(RECIPES),
        "out": str(root / "alternativas" / "busca-teste"),
        "root": root,
        "no_bridge": True,  # the reference as the catalogue places it (Lotes 3 to 5a)
        **more,
    }


@pytest.fixture
def prepared(tmp_path: Path, pair: Any) -> dict[str, Any]:
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    search, request = _search(tmp_path, pair, red)
    options = _options(request, manifest, root)
    report, code = ar.prepare_file(search, options)
    return {"report": report, "code": code, "root": root, "out": Path(options["out"]),
            "manifest": manifest, "search": search, "request": request, "red": red}  # fmt: skip


def test_the_recipes_agree_with_their_schema() -> None:
    document = _load(RECIPES)
    jsonschema.validate(document, _load(SEARCH / "reference-recipes.schema.json"))
    recipes = parse_recipes(document)
    profile = {s["source_id"] for s in _load(PROFILE)["sources"]}
    assert set(recipes.recipes) == profile - {"cbers4a-wpm-pan"}  # every alternative source
    tm, mss = recipes.recipes["landsat-tm"], recipes.recipes["landsat-mss"]
    assert sibling(f"{TM}_SR_B3.tif", tm.bands[1]) == f"{TM}_SR_B2.tif"
    assert sibling("LM05_L1TP_x_B2.TIF", mss.bands[1]) == "LM05_L1TP_x_B1.TIF"
    assert sibling("LM02_L1TP_x_B5.TIF", mss.bands[1]) == "LM02_L1TP_x_B4.TIF"  # Landsat 1-3
    with pytest.raises(SceneError):
        sibling("LM05_L1TP_x_B4.TIF", mss.bands[1])  # a near infrared never stands in
    broken = json.loads(json.dumps(document))
    broken["recipes"][0]["bands"][0]["weight"] = 0.7  # the weights no longer add to 1
    with pytest.raises(SceneError):
        parse_recipes(broken)


def test_reference_prepare_makes_the_scene_a_reference_of_the_photo(prepared: dict) -> None:
    report, out = prepared["report"], prepared["out"]
    assert prepared["code"] == ar.OK, report
    assert report["pairs"] == [NEW_PAIR] and report["left_out"] == []
    (made,) = report["prepared"]
    assert (made["source_id"], made["crs"], made["gsd_m"]) == ("landsat-tm", "EPSG:32623", 2.0)
    assert made["valid_fraction"] == 1.0 and made["photos"] == [TARGET]
    with rasterio.open(out / "referencias" / f"{made['asset_id']}.tif") as src:
        image = src.read(1)
        assert (src.count, src.dtypes[0], src.nodata) == (1, "uint8", 0)
        assert image.min() >= 1 and image.max() == 255  # stretched to 1..255, 0 is nodata
    manifest = _load(out / "manifest.json")
    jsonschema.validate(manifest, _load(CORPUS / "corpus-manifest.schema.json"))
    original = _load(prepared["manifest"])
    assert manifest["pairs"][: len(original["pairs"])] == original["pairs"]  # nothing changed
    source = next(s for s in manifest["sources"] if s["source_id"] == "landsat-tm")
    assert source["kind"] == "alternative_historical_satellite"
    new = next(p for p in manifest["pairs"] if p["pair_id"] == NEW_PAIR)
    assert new["gcp_set_id"] == NEW_PAIR
    assert new["reference_window"]["crs"] == "EPSG:32623"  # the whole prepared file
    gcp_entry = next(g for g in manifest["gcp_sets"] if g["gcp_set_id"] == NEW_PAIR)
    carried = _load(prepared["root"] / gcp_entry["path"])
    old_entry = next(g for g in original["gcp_sets"] if g["target_asset_id"] == TARGET)
    old = _load(prepared["root"] / old_entry["path"])
    assert carried["reference"]["crs"] == "EPSG:32623"
    for a, b in zip(old["points"], carried["points"], strict=True):
        assert a["target_px"] == b["target_px"]
        x, y = a["reference_xy"]
        assert b["reference_xy"] == pytest.approx([x, y - NORTH], abs=0.01)


def test_the_new_pair_is_matched_and_evaluated_against_the_alternative(
    prepared: dict, tmp_path: Path
) -> None:
    root, out = prepared["root"], prepared["out"]
    candidates = tmp_path / "candidatos"
    args = [str(out / "manifest.json"), "--profile", str(matching_profile(tmp_path))]
    code, report = run(*args, "--out", str(candidates), "--root", str(root), "--pair", NEW_PAIR)
    assert code == 0, json.dumps(report)[-1500:]
    candidate = _load(candidates / f"{NEW_PAIR}.json")
    assert candidate["status"] == "estimated"
    args = [str(out / "manifest.json"), "--candidates", str(candidates), "--root", str(root)]
    code, evaluated = run(*args, command="georef-evaluate")
    row = next(p for p in evaluated["pairs"] if p["pair_id"] == NEW_PAIR)
    assert row["rmse_m"] < 10.0, row  # the same geometry as the CBERS-4A pair


def test_a_scene_without_its_sibling_band_is_left_out(tmp_path: Path, pair: Any) -> None:
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    (red.parent / f"{TM}_SR_B2.tif").unlink()
    search, request = _search(tmp_path, pair, red)
    options = _options(request, manifest, root)
    report, code = ar.prepare_file(search, options)
    assert code == ar.PARTIAL and report["prepared"] == [] and report["pairs"] == []
    assert report["left_out"][0]["reason"] == f"arquivo ausente: {TM}_SR_B2.tif"
    assert _load(Path(options["out"]) / "manifest.json") == _load(manifest)  # nothing added


def test_a_catalogue_scene_is_read_from_the_scenes_folder(tmp_path: Path, pair: Any) -> None:
    """The scene found in a catalogue: its URL's file name in --scenes."""
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "baixadas", pair.reference)
    search, request = _search(tmp_path, pair, red, f"https://data.inpe.br/x/{red.name}")
    report, code = ar.prepare_file(search, _options(request, manifest, root))
    assert code == ar.PARTIAL and "--scenes" in report["left_out"][0]["reason"]
    options = _options(request, manifest, root, out=str(root / "alternativas" / "outra"))
    report, code = ar.prepare_file(search, options | {"scenes": str(red.parent)})
    assert code == ar.OK and report["pairs"] == [NEW_PAIR]


@pytest.mark.parametrize("case", ["outside_root", "not_empty", "other_request"])
def test_unusable_inputs_write_nothing(prepared: dict, case: str, tmp_path: Path) -> None:
    options = _options(prepared["request"], prepared["manifest"], prepared["root"])
    if case == "outside_root":
        options["out"] = str(tmp_path / "fora")
    elif case == "not_empty":
        options["out"] = str(prepared["out"])
    else:
        other = _load(prepared["request"]) | {"lot_id": "outro"}
        prepared["request"].write_text(json.dumps(other), encoding="utf-8")
        options["out"] = str(prepared["root"] / "alternativas" / "nova")
    report, code = ar.prepare_file(prepared["search"], options)
    assert code == ar.UNUSABLE and report["ok"] is False
    if case != "not_empty":
        assert not Path(options["out"]).exists()


def test_ops_reference_prepare_runs_from_the_cli(tmp_path: Path, pair: Any) -> None:
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    search, request = _search(tmp_path, pair, red)
    options = _options(request, manifest, root)
    args = [str(search), "--request", str(request), "--profile", str(PROFILE)]
    args += ["--manifest", str(manifest), "--recipes", str(RECIPES), "--out", options["out"]]
    code, report = run(*args, "--root", str(root), "--no-bridge", command="reference-prepare")
    assert code == ar.OK and report["pairs"] == [NEW_PAIR], report
    saved = _load(Path(options["out"]) / "prepared.json")
    assert (
        saved["pairs"] == report["pairs"] and saved["recipes_id"] == "receitas-de-referencia-0.1.0"
    )


def _lot(tmp_path: Path, rows: list[dict[str, Any]]) -> Path:
    path = tmp_path / "lot-results.json"
    path.write_text(json.dumps({"lot_id": "lote-teste", "photos": rows}), encoding="utf-8")
    return path


def test_ops_reference_request_asks_for_the_photos_left_without_result(
    tmp_path: Path, pair: Any
) -> None:
    """EPIC-059 Lote 5a: only the unusable photos; the area from the pair's window (where the
    photo was looked for), the CBERS-4A excluded for a photo that tried it directly; the
    epoch from the manifest's acquisition years."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import scene_request as sr
    from dsgeorref_geo.contexts.reference_discovery.domain.scenes import parse_scene_request

    manifest, _ = build_corpus(tmp_path, pair)
    lot = _lot(tmp_path, [
        {"image_id": TARGET, "usable": False, "direct_status": "rejected"},
        {"image_id": "faixa-a-alvo-2", "usable": True, "direct_status": "accepted"},
    ])  # fmt: skip
    out = tmp_path / "pedido.json"
    args = [str(lot), "--manifest", str(manifest), "--out", str(out)]
    code, report = run(*args, "--exclude-tried", "cbers4a-wpm-pan", command="reference-request")
    assert code == sr.OK, report
    request = _load(out)
    parse_scene_request(request)
    (photo,) = request["photos"]
    assert photo["photo_id"] == TARGET and photo["exclude_sources"] == ["cbers4a-wpm-pan"]
    assert photo["area"] == {"kind": "bbox", "bounds": _lonlat(pair.bounds)}
    assert photo["uncertainty_m"] == 0.0 and report["photos"][0]["area_from"] == "reference_window"
    acquired = {a["asset_id"]: a["acquired"] for a in _load(manifest)["assets"]}
    year = int(acquired[TARGET][:4])
    assert request["epoch"] == [year, year] and request["lot_id"] == "lote-teste"
    # nothing left to search: nothing written
    everything = _lot(tmp_path, [{"image_id": TARGET, "usable": True, "direct_status": "accepted"}])
    report, code = sr.request_file(everything, {"manifest": manifest, "out": tmp_path / "x.json"})
    assert code == sr.NOTHING and not (tmp_path / "x.json").exists()
    # an existing request is never overwritten
    _, code = sr.request_file(lot, {"manifest": manifest, "out": out})
    assert code == sr.UNUSABLE


def _round_plan(tmp_path: Path, search: Path, request: Path, answer: str, name: str) -> Path:
    """The round's reference-plan (EPIC-060 Lote 2): the policy's preview and, answered 1,
    the operator's consent."""
    out = tmp_path / name
    options = {"request": str(request), "recipes": str(RECIPES), "profile": str(PROFILE),
               "catalogues": str(ROOT / "infra/sources/busca-de-cenas/catalogos-de-cenas.json"),
               "out": str(out), "scenes": None, "acquisition_policy": str(ACQUISITION_POLICY),
               "by": "raphaelperrut"}  # fmt: skip
    answers = iter([answer, ""])
    rp.plan_file(search, options, lambda question, default: next(answers))
    return out


def test_reference_prepare_downloads_what_a_catalogue_scene_lacks(
    tmp_path: Path, pair: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--download hands the scene's own file and its sibling to the gateway (the downloader is
    tested on the local mirror in tests/geo/reference_discovery); then it is prepared. Since
    EPIC-060 Lote 2 (ADR-069) only what the round's plan shows and the operator consented to,
    and the ledger goes on: downloaded, then used."""
    manifest, root = build_corpus(tmp_path, pair)
    served = _landsat(tmp_path / "servidor", pair.reference)
    asked: list[list[str]] = []

    class Downloads:
        def __init__(self, catalogues: Path, profile: Any, policy: Path, folder: Path,
                     options: Any) -> None:  # fmt: skip
            self.folder, self.done, self.reused = folder, [], []

        def fetch(self, scene: Any, names: list[str]) -> None:
            asked.append(names)
            self.folder.mkdir(parents=True, exist_ok=True)
            for name in names:
                (self.folder / name).write_bytes((served.parent / name).read_bytes())
                self.done.append({"scene_id": scene["scene_id"], "file": name})

    monkeypatch.setattr(ar, "SceneDownloads", Downloads)
    search, request = _search(tmp_path, pair, served, f"https://data.inpe.br/x/{served.name}")
    options = _options(request, manifest, root, scenes=str(tmp_path / "cenas"))
    without = options | {"download": True}
    report, code = ar.prepare_file(search, without)
    assert code == ar.UNUSABLE and "--catalogues" in report["problems"][0]
    full = without | {"catalogues": "c.json", "policy": "p.json"}
    report, code = ar.prepare_file(search, full)
    assert code == ar.UNUSABLE and "--plan" in report["problems"][0]  # never without the policy
    refused = full | {"plan": str(_round_plan(tmp_path, search, request, "2", "plano-2")),
                      "acquisition_policy": str(ACQUISITION_POLICY)}  # fmt: skip
    report, code = ar.prepare_file(search, refused)
    assert code == ar.PARTIAL and asked == [], report
    assert "sem consentimento" in report["left_out"][0]["reason"]
    shutil.rmtree(Path(options["out"]))
    plan = _round_plan(tmp_path, search, request, "1", "plano-1")
    consented = {"plan": str(plan), "acquisition_policy": str(ACQUISITION_POLICY)}
    report, code = ar.prepare_file(search, full | consented)
    assert code == ar.OK and report["pairs"] == [NEW_PAIR], report
    assert asked == [[served.name, f"{TM}_SR_B2.tif"]]
    assert [d["file"] for d in report["downloaded"]] == asked[0]
    assert report["acquisition"]["states"] == {TM: "used"}
    ledger = _load(Path(options["out"]) / "aquisicao.json")
    jsonschema.validate(ledger, _load(ACQUISITION / "acquisition-ledger.schema.json"))
    assert [e["state"] for e in ledger["entries"]] == [
        "searched", "selected", "previewed", "consented", "downloaded", "used"]  # fmt: skip


def test_a_plan_of_another_policy_or_edited_after_its_preview_is_refused(
    tmp_path: Path, pair: Any
) -> None:
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    search, request = _search(tmp_path, pair, red)
    plan = _round_plan(tmp_path, search, request, "1", "plano")
    options = _options(request, manifest, root) | {"plan": str(plan)}
    other = tmp_path / "outra.json"
    other.write_text(json.dumps(_load(ACQUISITION_POLICY) | {"mode": "automatic"}), "utf-8")
    report, code = ar.prepare_file(search, options | {"acquisition_policy": str(other)})
    assert code == ar.UNUSABLE and "não é a do plano" in report["problems"][0]
    shown = _load(plan / "plano.json")
    shown["scenes_needed"][0]["bytes"] = 1  # a smaller download than the one consented to
    (plan / "plano.json").write_text(json.dumps(shown), "utf-8")
    own = {"acquisition_policy": str(ACQUISITION_POLICY)}
    report, code = ar.prepare_file(search, options | own)
    assert code == ar.UNUSABLE and "mudou depois da prévia" in report["problems"][0]


def test_the_ast10_search_script_calls_only_commands_of_the_cli() -> None:
    """EPIC-059 Lote 5a: every `ops` command the AST-10 script runs is in the CLI contract;
    the photos that tried the CBERS-4A look elsewhere, the scenes are downloaded through the
    gateway, and only the new pairs are matched."""
    import re

    script = (ROOT / "infra/benchmarks/corpora/ast10-mi1991/epic-059-busca.ps1").read_text("utf-8")
    cli = ROOT / "contracts/contexts/operator_experience/cli"
    contract = _load(next(cli.glob("*/cli.json")))
    called = set(re.findall(r'Ops "([a-z-]+)"', script))
    assert called == {"reference-request", "reference-search", "reference-prepare",
                      "georef-estimation-sweep", "georef-verify", "georef-evaluate",
                      "reference-next", "reference-cascade", "reference-plan",
                      "camera-fit"}  # fmt: skip
    assert all(f"ops {c}" in contract["local_commands"] for c in called)
    assert '"--exclude-tried", "cbers4a-wpm-pan"' in script
    assert '"--download", "--catalogues", $Catalogos, "--policy", $Politica)' in script
    assert "+ $Baixar + $Ponte)" in script and '$plano.decision -eq "folder"' in script
    assert "+ $Selecao" in script and "--pair" in script
    for flag in ("--bridge-profile", "--sgv-profile", "--no-bridge"):  # Lote 6b
        assert f'"{flag}"' in script
    for path in re.findall(r'"((?:infra|contracts)\\[^"$]+\.json)"', script):
        assert (ROOT / path.replace("\\", "/")).is_file(), path


def test_a_scene_of_a_decade_the_lot_has_not_is_declared_among_the_strata(
    tmp_path: Path, pair: Any
) -> None:
    """The AST-10 run of 17/12/2026: a TM of 1998 made the derived manifest invalid (the
    decade 1990 was not among the lot's strata); now it is declared there."""
    manifest, root = build_corpus(tmp_path, pair)
    assert 1990 not in _load(manifest)["strata"]["decade"]
    red = _landsat(tmp_path / "landsat", pair.reference)
    search, request = _search(tmp_path, pair, red, date="1998-09-06")
    options = _options(request, manifest, root)
    report, code = ar.prepare_file(search, options)
    assert code == ar.OK and report["pairs"] == [NEW_PAIR], report
    derived = _load(Path(options["out"]) / "manifest.json")
    assert 1990 in derived["strata"]["decade"] and derived["strata"]["decade"] == sorted(
        derived["strata"]["decade"]
    )
    asset = next(a for a in derived["assets"] if a["source_id"] == "landsat-tm")
    assert (asset["decade"], asset["acquired"]) == (1990, "1998-09-06")


def test_without_acquisition_years_the_epoch_is_the_photos_decade(
    tmp_path: Path, pair: Any
) -> None:
    """The AST-10 manifest gives only the decade of its photos: the epoch is that decade, so
    the ranking still prefers the oldest scene (the run of 17/12/2026 had no epoch)."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import scene_request as sr

    manifest, _ = build_corpus(tmp_path, pair)
    document = _load(manifest)
    for asset in document["assets"]:
        asset.pop("acquired", None)
    manifest.write_text(json.dumps(document), encoding="utf-8")
    lot = _lot(tmp_path, [{"image_id": TARGET, "usable": False, "direct_status": "rejected"}])
    out = tmp_path / "pedido.json"
    report, code = sr.request_file(lot, {"manifest": manifest, "out": out})
    decade = next(a["decade"] for a in document["assets"] if a["asset_id"] == TARGET)
    assert code == sr.OK and _load(out)["epoch"] == [decade, decade + 9], report


def test_a_refused_derived_manifest_leaves_nothing_in_the_output(
    tmp_path: Path, pair: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The references are written before the derived manifest is checked: when the check
    refuses it, nothing of them is left, so the same --out can be used again."""
    from dsgeorref_geo.contexts.geometric_quality.domain import corpus

    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    search, request = _search(tmp_path, pair, red)
    options = _options(request, manifest, root)

    def refuse(self: Any) -> Any:
        raise corpus.CorpusError("recusado no teste")

    monkeypatch.setattr(ar.Derived, "checked", refuse)
    report, code = ar.prepare_file(search, options)
    assert code == ar.UNUSABLE and "recusado no teste" in report["problems"][0]
    assert not Path(options["out"]).exists()


def test_the_lot_masks_serve_the_derived_manifest(prepared: dict, tmp_path: Path) -> None:
    """The AST-10 run of 17/12/2026: the masks of the lot were refused for the derived
    manifest (another corpus digest), though its targets are the same files. They now serve
    the photos both manifests have with the same bytes, and only those."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.masking import masks_of
    from dsgeorref_geo.contexts.geometric_quality.domain import corpus

    root, out = prepared["root"], prepared["out"]
    masks = tmp_path / "mascaras"
    argv = [str(prepared["manifest"]), "--mask-profile", str(MASK_PROFILE), "--out", str(masks)]
    code, _ = run(*argv, "--root", str(root), command="georef-masks")
    assert code == 0
    derived = corpus.parse(_load(out / "manifest.json"))
    found = masks_of(masks, derived)
    assert TARGET in found
    candidates = tmp_path / "candidatos"
    args = [str(out / "manifest.json"), "--profile", str(matching_profile(tmp_path))]
    args += ["--out", str(candidates), "--root", str(root), "--masks", str(masks)]
    code, report = run(*args, "--pair", NEW_PAIR)
    assert code == 0, json.dumps(report)[-800:]
    other = _load(out / "manifest.json")
    for asset in other["assets"]:
        if asset["role"] == "target":
            asset["sha256"] = "0" * 64  # other bytes: the masks are not theirs
    with pytest.raises(corpus.CorpusError, match="outro corpus"):
        masks_of(masks, corpus.parse(other))


def test_a_lot_id_with_an_underscore_becomes_the_request_id(tmp_path: Path, pair: Any) -> None:
    """The AST-10 run of 17/12/2026: `ast10-validation_protected-2` was refused as the
    request's lot_id; it becomes `ast10-validation-protected-2`."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import scene_request as sr

    manifest, _ = build_corpus(tmp_path, pair)
    rows = [{"image_id": TARGET, "usable": False, "direct_status": "rejected"}]
    lot = tmp_path / "lot-results.json"
    lot.write_text(json.dumps({"lot_id": "ast10-validation_protected-2", "photos": rows}), "utf-8")
    out = tmp_path / "pedido.json"
    report, code = sr.request_file(lot, {"manifest": manifest, "out": out})
    assert code == sr.OK, report
    assert _load(out)["lot_id"] == report["lot_id"] == "ast10-validation-protected-2"


# EPIC-059 Lote 6b: the bridge to the CBERS-4A (ADR-068 D11-D15) and the valid coverage.
RECIPES_02 = ROOT / "infra/discovery-profiles/receitas-de-referencia-0.2.0.json"
PROFILE_02 = ROOT / "infra/discovery-profiles/busca-espacotemporal-0.2.0.json"
SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
SHIFT_M = 300.0  # the TM's own position, off by this much to the east
INSET = 400.0  # the photo's area that far inside the world, so a scene off by 300 m covers it


def _shifted_landsat(folder: Path, reference: Path, east: float = SHIFT_M) -> Path:
    red = _landsat(folder, reference)
    for path in (red, red.with_name(f"{TM}_SR_B2.tif")):
        with rasterio.open(path, "r+") as dst:
            t = dst.transform
            dst.transform = rasterio.Affine(t.a, t.b, t.c + east, t.d, t.e, t.f)
    return red


# The SGV the AST-10 script gives the bridge: it measures the useful area by the analysis mask,
# which for a scene is its valid data (the Owner's run of 17/12/2026 refused every bridge for
# want of a photo's mask).
OFFICIAL_SGV = ROOT / "infra/quality-profiles/official/profiles/sgv-aerofoto-historica@0.3.0.json"


def _bridged(tmp_path: Path, **more: Any) -> dict[str, Any]:
    return {"no_bridge": False, "recipes": str(RECIPES_02),
            "bridge_profile": str(matching_profile(tmp_path)),
            "sgv_profile": str(OFFICIAL_SGV), **more}  # fmt: skip


def test_the_bridge_puts_the_old_scene_where_the_cbers_says_and_records_why(
    tmp_path: Path, pair: Any
) -> None:
    """A TM whose own position is 300 m off is matched to the CBERS-4A first: accepted by
    the SGV, the shift is measured, the scene is warped onto the CBERS-4A's grid, and the
    photo matched against it lands on the ground truth."""
    manifest, root = build_corpus(tmp_path, pair)
    red = _shifted_landsat(tmp_path / "landsat", pair.reference)
    search, request = _search(tmp_path, pair, red, inset=INSET)
    options = _options(request, manifest, root, **_bridged(tmp_path))
    report, code = ar.prepare_file(search, options)
    assert code == ar.OK, report
    (made,) = report["prepared"]
    assert made["bridge"]["verdict"] == "accepted" and made["crs"] == "EPSG:32723"
    assert made["bridge"]["applied"] is True and "corrigida" in made["bridge"]["correction"]
    assert made["bridge"]["shift_m"]["median"] == pytest.approx(SHIFT_M, abs=15)
    out = Path(options["out"])
    record = _load(out / made["bridge"]["record"])
    jsonschema.validate(record, _load(SEARCH / "reference-bridge.schema.json"))
    assert record["scene"]["position"] == "grid" and record["buffer_m"] == 500.0
    assert record["matching_profile"]["working_gsd_m"] >= 2.0
    assert made["coverage"][TARGET] >= 0.95
    candidates = tmp_path / "candidatos"
    args = [str(out / "manifest.json"), "--profile", str(matching_profile(tmp_path))]
    code, _ = run(*args, "--out", str(candidates), "--root", str(root), "--pair", NEW_PAIR)
    assert code == 0
    args = [str(out / "manifest.json"), "--candidates", str(candidates), "--root", str(root)]
    _, evaluated = run(*args, command="georef-evaluate")
    row = next(p for p in evaluated["pairs"] if p["pair_id"] == NEW_PAIR)
    assert row["rmse_m"] < 10.0, row  # the 300 m are gone


def test_without_the_bridge_the_shift_stays(tmp_path: Path, pair: Any) -> None:
    """The same scene as the catalogue places it: the photo inherits the 300 m."""
    manifest, root = build_corpus(tmp_path, pair)
    red = _shifted_landsat(tmp_path / "landsat", pair.reference)
    search, request = _search(tmp_path, pair, red, inset=INSET)
    options = _options(request, manifest, root)
    report, code = ar.prepare_file(search, options)
    assert code == ar.OK and report["prepared"][0]["bridge"] is None
    out, candidates = Path(options["out"]), tmp_path / "candidatos"
    args = [str(out / "manifest.json"), "--profile", str(matching_profile(tmp_path))]
    run(*args, "--out", str(candidates), "--root", str(root), "--pair", NEW_PAIR)
    args = [str(out / "manifest.json"), "--candidates", str(candidates), "--root", str(root)]
    _, evaluated = run(*args, command="georef-evaluate")
    row = next(p for p in evaluated["pairs"] if p["pair_id"] == NEW_PAIR)
    assert row["rmse_m"] == pytest.approx(SHIFT_M, abs=20), row


def test_a_scene_with_a_grid_the_comparison_does_not_place_stands_by_its_own_position(
    tmp_path: Path, pair: Any
) -> None:
    """D21: a TM whose comparison the SGV does not accept (here it shows another place) is not
    corrected, and stands where its own grid puts it; the record says why."""
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    for path in (red, red.with_name(f"{TM}_SR_B2.tif")):
        with rasterio.open(path, "r+") as dst:
            shape = (dst.height, dst.width)
            dst.write(np.random.default_rng(7).integers(1, 60000, shape, dtype=np.uint16), 1)
    search, request = _search(tmp_path, pair, red)
    options = _options(request, manifest, root, **_bridged(tmp_path))
    report, code = ar.prepare_file(search, options)
    assert code == ar.OK, report
    (made,) = report["prepared"]
    assert made["bridge"]["verdict"] != "accepted" and made["bridge"]["applied"] is False
    assert made["crs"] == "EPSG:32623"  # the scene's own grid, not the CBERS-4A's
    record = _load(Path(options["out"]) / made["bridge"]["record"])
    assert record["used"] is True and record["output"] is None
    assert record["correction"].startswith("comparação não aceita")


def test_a_scene_in_its_place_is_compared_and_not_corrected(tmp_path: Path, pair: Any) -> None:
    """D21: the AST-10's TM was half a pixel off and its correction did not help; a scene the
    comparison finds within a pixel of where it says it is stays as it is."""
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    search, request = _search(tmp_path, pair, red)
    options = _options(request, manifest, root, **_bridged(tmp_path))
    report, code = ar.prepare_file(search, options)
    assert code == ar.OK, report
    (made,) = report["prepared"]
    assert made["bridge"]["verdict"] == "accepted" and made["bridge"]["applied"] is False
    assert made["bridge"]["shift_m"]["median"] <= 2.0 and made["crs"] == "EPSG:32623"
    assert "sem correção" in made["bridge"]["correction"]


@pytest.mark.parametrize("bridged", [False, True])
def test_a_photo_the_chosen_scene_covers_in_part_is_completed_by_another(
    tmp_path: Path, pair: Any, bridged: bool
) -> None:
    """D20 (17/12/2026): the 03709 had 18% of valid pixels in its TM and the 11790 needed two
    SPOT scenes. The chosen TM has data only on the west third; the search also saw another TM
    of the same source, and the reference becomes both, covering the photo whole."""
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    for path in (red, red.with_name(f"{TM}_SR_B2.tif")):
        with rasterio.open(path, "r+") as dst:
            data = dst.read(1)
            data[:, data.shape[1] // 3 :] = 0
            dst.write(data, 1)
    other_id = "LT05_L2SP_221069_19860104_20200917_02_T1"
    other = _landsat(tmp_path / "vizinha", pair.reference)
    for band in ("B3", "B2"):
        other.with_name(f"{TM}_SR_{band}.tif").rename(other.with_name(f"{other_id}_SR_{band}.tif"))
    other = other.with_name(f"{other_id}_SR_B3.tif")
    w, s, e, n = _lonlat(pair.bounds)
    ring = ((w - 0.05, s - 0.05), (e + 0.05, s - 0.05), (e + 0.05, n + 0.05), (w - 0.05, n + 0.05))
    neighbour = Scene(other_id, "landsat-tm", "1986-01-04T00:00:00Z", 30.0, (*ring, ring[0]),
                      str(other), other.stat().st_size, "available")  # fmt: skip
    search, request = _search(tmp_path, pair, red, inset=200.0, others=(neighbour,))
    assert _load(search / "reference-search.json")["chosen"] == [TM]
    options = _options(request, manifest, root, **(_bridged(tmp_path) if bridged else {}))
    report, code = ar.prepare_file(search, options)
    assert code == ar.OK, report
    (made,) = report["prepared"]
    assert made["coverage"][TARGET] == 1.0 and made["left"] == []
    (joined,) = made["mosaic"]
    assert (joined["scene_id"], joined["used"]) == (other_id, True)
    assert (joined["bridge"] is None) is not bridged  # each piece compared on its own
    out = Path(options["out"])
    assert (out / "pecas" / f"{made['asset_id']}.tif").is_file()
    candidates = tmp_path / "candidatos"
    args = [str(out / "manifest.json"), "--profile", str(matching_profile(tmp_path))]
    code, _ = run(*args, "--out", str(candidates), "--root", str(root), "--pair", NEW_PAIR)
    assert code == 0
    args = [str(out / "manifest.json"), "--candidates", str(candidates), "--root", str(root)]
    _, evaluated = run(*args, command="georef-evaluate")
    row = next(p for p in evaluated["pairs"] if p["pair_id"] == NEW_PAIR)
    assert row["rmse_m"] < 10.0, row


def test_the_bridge_needs_its_profiles_and_buffers(tmp_path: Path, pair: Any) -> None:
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    search, request = _search(tmp_path, pair, red)
    for more, problem in (
        ({"no_bridge": False, "recipes": str(RECIPES_02)}, "--bridge-profile"),
        (_bridged(tmp_path, recipes=str(RECIPES)), "bridge.buffer_m"),
    ):
        report, code = ar.prepare_file(search, _options(request, manifest, root, **more))
        assert code == ar.UNUSABLE and problem in report["problems"][0], report


def test_a_photo_the_scene_covers_too_little_gets_no_pair(tmp_path: Path, pair: Any) -> None:
    """The AST-10 run of 17/12/2026: the 03709 had 18% of valid pixels in its TM. Below the
    search's minimum coverage (95%) the pair is not made, and the reason says how much."""
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    for path in (red, red.with_name(f"{TM}_SR_B2.tif")):
        with rasterio.open(path, "r+") as dst:
            data = dst.read(1)
            data[:, data.shape[1] // 3 :] = 0  # two thirds of the scene without data
            dst.write(data, 1)
    search, request = _search(tmp_path, pair, red)  # no other scene to complete it
    options = _options(request, manifest, root)
    report, code = ar.prepare_file(search, options)
    assert code == ar.PARTIAL and report["pairs"] == [], report
    assert report["left_out"][0]["reason"].startswith("cobertura válida abaixo de 95%")
    assert not list((Path(options["out"]) / "referencias").glob("*.tif"))


def test_a_level_1a_scene_enters_only_through_the_bridge(tmp_path: Path, pair: Any) -> None:
    """A SPOT XS file without a grid, positioned by four corner points 500 m off: without the
    bridge it is refused; with it, it becomes the photo's reference on the CBERS-4A grid."""
    from rasterio.control import GroundControlPoint

    manifest, root = build_corpus(tmp_path, pair)
    with rasterio.open(pair.reference) as src:
        world, size = src.read(1), src.width
        corners = [src.transform * (c, r) for c, r in
                   ((0, 0), (src.width, 0), (src.width, src.height), (0, src.height))]  # fmt: skip
    to_degrees = pyproj.Transformer.from_crs("EPSG:32723", "EPSG:4326", always_xy=True)
    points = []
    for (x, y), (c, r) in zip(corners, ((0, 0), (size, 0), (size, size), (0, size)),
                              strict=True):  # fmt: skip
        lon, lat = to_degrees.transform(x + 500.0, y)
        points.append(GroundControlPoint(row=r, col=c, x=lon, y=lat))
    folder = tmp_path / "spot"
    folder.mkdir()
    spot = folder / "cena_XS.TIF"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rasterio.open(spot, "w", driver="GTiff", width=size, height=size, count=3,
                           dtype="uint8") as dst:  # fmt: skip
            for band in (1, 2, 3):
                dst.write(world, band)
            dst.gcps = (points, "EPSG:4326")
    w, s, e, n = pair.bounds
    area = _lonlat((w + 600.0, s + 600.0, e - 600.0, n - 600.0))  # room for the 500 m
    request = {"schema_version": "1.0.0", "lot_id": "lote-teste", "epoch": [1964, 1967],
               "photos": [{"photo_id": TARGET, "area": {"kind": "bbox", "bounds": area},
                           "uncertainty_m": 100.0, "exclude_sources": []}]}  # fmt: skip
    footprint = scene_position(spot).footprint
    scene = Scene("cena", "spot-xs", "1988-07-18", None, footprint, str(spot),
                  spot.stat().st_size, "available")  # fmt: skip

    def fetch(source: Any, *_: Any) -> list[Scene]:
        return [scene] if source.source_id == "spot-xs" else []

    head = {"search_id": "busca-spot", "created_at": "2026-12-17T00:00:00+00:00"}
    document = result_document(head, request, _load(PROFILE_02), fetch)
    search = tmp_path / "busca"
    search.mkdir()
    (search / "reference-search.json").write_text(json.dumps(document), encoding="utf-8")
    request_path = tmp_path / "pedido.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    plain = _options(request_path, manifest, root, profile=str(PROFILE_02), recipes=str(RECIPES_02))
    report, code = ar.prepare_file(search, plain)
    assert code == ar.PARTIAL and "precisa da ponte" in report["left_out"][0]["reason"]
    bridged = plain | _bridged(tmp_path) | {"out": str(root / "alternativas" / "spot")}
    report, code = ar.prepare_file(search, bridged)
    assert code == ar.OK, report
    (made,) = report["prepared"]
    assert made["bridge"]["verdict"] == "accepted" and made["pairs"] == [f"{POSITIVE}-spot-xs"]
    assert made["bridge"]["shift_m"]["median"] == pytest.approx(500.0, abs=30)
    record = _load(Path(bridged["out"]) / made["bridge"]["record"])
    assert record["scene"]["position"] == "gcps" and record["buffer_m"] == 2000.0


def test_a_local_index_finds_the_file_whatever_the_case_of_its_extension(tmp_path: Path) -> None:
    """Asked by the Owner (17/12/2026): the SWH delivers `.TIF`; the index may say either."""
    from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.catalogue import resolve

    (tmp_path / "cena.TIF").write_bytes(b"x")
    index = {"schema_version": "1.0.0", "source_id": "spot-xs",
             "scenes": [{"scene_id": "a", "file": "cena.tif", "datetime": "1988-07-18",
                         "cloud": None},
                        {"scene_id": "b", "file": "cena.TIF", "datetime": "1988-07-18",
                         "cloud": None}]}  # fmt: skip
    jsonschema.validate(index, _load(SEARCH / "local-scenes.schema.json"))
    assert [s.file for s in parse_local_scenes(index, "spot-xs")] == ["cena.tif", "cena.TIF"]
    assert resolve(tmp_path, "cena.tif").name == "cena.TIF"
    assert resolve(tmp_path, "cena.TIF").name == "cena.TIF"


def test_a_photo_two_chosen_scenes_cover_is_paired_once(tmp_path: Path, pair: Any) -> None:
    """The Owner's run of 18/12/2026: the 11790 was covered by both SPOT scenes the search
    chose; the first became the mosaic of the two, and the second tried to pair the photo
    again (`KeyError` on the derived pair). A photo gets one reference per source."""
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    other_id = "LT05_L2SP_221069_19851219_20200918_02_T1"
    other = _landsat(tmp_path / "vizinha", pair.reference)
    for band in ("B3", "B2"):
        other.with_name(f"{TM}_SR_{band}.tif").rename(other.with_name(f"{other_id}_SR_{band}.tif"))
    other = other.with_name(f"{other_id}_SR_B3.tif")
    for path, keep_west in ((red, True), (other, False)):  # each has data on half of it
        for band in (path, path.with_name(path.name.replace("_SR_B3", "_SR_B2"))):
            with rasterio.open(band, "r+") as dst:
                data = dst.read(1)
                half = data.shape[1] // 2
                if keep_west:
                    data[:, half:] = 0
                else:
                    data[:, :half] = 0
                dst.write(data, 1)
    w, s, e, n = _lonlat(pair.bounds)
    middle = (w + e) / 2
    west = ((w - 0.05, s - 0.05), (middle + 0.001, s - 0.05), (middle + 0.001, n + 0.05),
            (w - 0.05, n + 0.05))  # fmt: skip
    east = ((middle - 0.001, s - 0.05), (e + 0.05, s - 0.05), (e + 0.05, n + 0.05),
            (middle - 0.001, n + 0.05))  # fmt: skip
    first = Scene(TM, "landsat-tm", "1985-12-19T00:00:00Z", 10.0, (*west, west[0]), str(red),
                  red.stat().st_size, "available")  # fmt: skip
    second = Scene(other_id, "landsat-tm", "1985-12-19T00:00:00Z", 10.0, (*east, east[0]),
                   str(other), other.stat().st_size, "available")  # fmt: skip
    request = {"schema_version": "1.0.0", "lot_id": "lote-teste", "epoch": [1964, 1967],
               "photos": [{"photo_id": TARGET, "area": {"kind": "bbox",
                                                         "bounds": _lonlat(pair.bounds)},
                           "uncertainty_m": 0.0, "exclude_sources": []}]}  # fmt: skip

    def fetch(source: Any, *_: Any) -> list[Scene]:
        return [first, second] if source.source_id == "landsat-tm" else []

    head = {"search_id": "busca-teste", "created_at": "2026-12-18T00:00:00+00:00"}
    document = result_document(head, request, _load(PROFILE), fetch)
    assert sorted(document["chosen"]) == sorted([TM, other_id])  # both chosen
    search = tmp_path / "busca"
    search.mkdir()
    (search / "reference-search.json").write_text(json.dumps(document), encoding="utf-8")
    pedido = tmp_path / "pedido.json"
    pedido.write_text(json.dumps(request), encoding="utf-8")
    options = _options(pedido, manifest, root)
    report, code = ar.prepare_file(search, options)
    assert code == ar.OK, report
    (made,) = report["prepared"]
    assert made["pairs"] == [NEW_PAIR] and made["coverage"][TARGET] >= 0.95
    assert [m["used"] for m in made["mosaic"]] == [True]
    assert len(report["already_covered"]) == 1


def test_a_scene_of_the_operator_folder_is_provided_not_acquired(tmp_path: Path, pair: Any) -> None:
    """ADR-069 D7: the operator's folder is no acquisition: no consent, and the ledger says it
    was provided, then used."""
    manifest, root = build_corpus(tmp_path, pair)
    red = _landsat(tmp_path / "landsat", pair.reference)
    search, request = _search(tmp_path, pair, red)
    plan = _round_plan(tmp_path, search, request, "1", "plano")
    assert not (plan / "consentimento.json").exists()
    options = _options(request, manifest, root) | {
        "plan": str(plan), "acquisition_policy": str(ACQUISITION_POLICY)}  # fmt: skip
    report, code = ar.prepare_file(search, options)
    assert code == ar.OK and report["acquisition"]["states"] == {TM: "used"}, report
    ledger = _load(Path(options["out"]) / "aquisicao.json")
    assert [e["state"] for e in ledger["entries"]][-2:] == ["provided", "used"]


def test_each_photo_is_matched_in_its_own_window_of_the_scene() -> None:
    """EPIC-112 Lote 3: the prepared scene covers the whole lot; the derived pair keeps the
    photo's window, in the scene's CRS (Landsat: northern zone) and inside the file. A pair
    without a window, or one the file does not reach, takes the whole file."""
    whole = (691695.0, -1944855.0, 722715.0, -1876815.0)
    ref = am.Reference("cena", "landsat-tm", "c.tif", "a" * 64, 1, "EPSG:32622", 30.0,
                       "1984-08-14", whole)  # fmt: skip
    own = {"crs": "EPSG:32722", "bounds": [700000.0, 8070000.0, 717000.0, 8087000.0]}
    window = am._window({"reference_window": own}, ref)
    assert window["crs"] == "EPSG:32622"
    assert window["bounds"] == pytest.approx([700000.0, -1930000.0, 717000.0, -1913000.0], abs=1)
    edge = {"crs": "EPSG:32622", "bounds": [680000.0, -1930000.0, 697000.0, -1913000.0]}
    assert am._window({"reference_window": edge}, ref)["bounds"][0] == whole[0]
    far = {"crs": "EPSG:32622", "bounds": [100000.0, -1930000.0, 117000.0, -1913000.0]}
    for pair in ({}, {"reference_window": None}, {"reference_window": far}):
        assert am._window(pair, ref)["bounds"] == list(whole)
