"""EPIC-059 Lote 6c: the cascade of sources end to end (ADR-068 D16, D17).

Round 1 tries the photo against a Landsat TM that shows another place (the SGV does not accept
it); `ops reference-next` asks the next round without the TM; round 2 finds the SPOT XS scene
of the same place (step 4 of the profile 0.3.0, the TM excluded) and the SGV accepts it;
`ops reference-next` then has nothing left, and `ops reference-cascade` keeps the SPOT."""

import json
import re
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest
import rasterio
from conftest import POSITIVE, build_corpus, matching_profile, run
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import alternative_references as ar
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import Scene, result_document
from test_alternative_references import TARGET, TM, _landsat, _lonlat

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SEARCH = ROOT / "contracts/contexts/reference_discovery/geo/busca-espacotemporal"
PROFILE = ROOT / "infra/discovery-profiles/busca-espacotemporal-0.3.0.json"
RECIPES = ROOT / "infra/discovery-profiles/receitas-de-referencia-0.2.0.json"
SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
SPOT = "spot-1-xs-013-018"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _spot(folder: Path, reference: Path) -> Path:
    """The SPOT XS scene of the photo's place: the world on the reference's own grid, three
    bands (the recipe greys XS1 and XS2)."""
    folder.mkdir(parents=True)
    with rasterio.open(reference) as src:
        world, meta = src.read(1), src.profile
    path = folder / "spot.TIF"
    with rasterio.open(path, "w", **{**meta, "count": 3, "dtype": "uint8", "nodata": None}) as dst:
        for band in (1, 2, 3):
            dst.write(world.astype(np.uint8), band)
    return path


def _round(tmp: Path, pair: Any, request: dict[str, Any], scenes: dict[str, Scene]) -> Path:
    """The round's search, recorded: each source answers its scene, if any."""

    def fetch(source: Any, *_: Any) -> list[Scene]:
        return [scenes[source.source_id]] if source.source_id in scenes else []

    head = {"search_id": tmp.name, "created_at": "2026-12-17T00:00:00+00:00"}
    document = result_document(head, request, _load(PROFILE), fetch)
    folder = tmp / "busca"
    folder.mkdir(parents=True)
    (folder / "reference-search.json").write_text(json.dumps(document), encoding="utf-8")
    (tmp / "pedido.json").write_text(json.dumps(request), encoding="utf-8")
    return folder


def _matched(tmp: Path, manifest: Path, root: Path, pairs: list[str]) -> Path:
    """georef-run and georef-verify of the round's new pairs: the verdicts folder."""
    candidates, verdicts = tmp / "candidatos", tmp / "vereditos"
    args = [str(manifest), "--profile", str(matching_profile(tmp)), "--out", str(candidates)]
    run(*args, "--root", str(root), *[a for p in pairs for a in ("--pair", p)])
    verify = [str(manifest), "--candidates", str(candidates), "--root", str(root)]
    sgv = str(SGV / "examples/sgv-profile.example.json")
    code, _ = run(*verify, "--sgv-profile", sgv, "--out", str(verdicts), command="georef-verify")
    assert code in (0, 3)
    return verdicts


def _operational(manifest: Path) -> None:
    """The same lot as an operational one (manifest 1.2.0): no ground truth at all."""
    document = _load(manifest)
    document.update(schema_version="1.2.0", purpose="operational", gcp_sets=[])
    for p in document["pairs"]:
        p.pop("gcp_set_id", None)
    manifest.write_text(json.dumps(document), encoding="utf-8")


@pytest.fixture(params=["benchmark", "operational"])
def cascade(tmp_path: Path, pair: Any, request: pytest.FixtureRequest) -> dict[str, Any]:
    manifest, root = build_corpus(tmp_path, pair)
    if request.param == "operational":  # a lot to deliver goes the same way (no ground truth)
        _operational(manifest)
    red = _landsat(tmp_path / "landsat", pair.reference)
    for path in (red, red.with_name(f"{TM}_SR_B2.tif")):  # another place
        with rasterio.open(path, "r+") as dst:
            shape = (dst.height, dst.width)
            dst.write(np.random.default_rng(11).integers(1, 60000, shape, dtype=np.uint16), 1)
    spot = _spot(tmp_path / "spot", pair.reference)
    area = _lonlat(pair.bounds)
    w, s, e, n = area
    big = ((w - 0.05, s - 0.05), (e + 0.05, s - 0.05), (e + 0.05, n + 0.05), (w - 0.05, n + 0.05))
    scenes = {
        "landsat-tm": Scene(TM, "landsat-tm", "1985-12-19T00:00:00Z", 10.0, (*big, big[0]),
                            str(red), red.stat().st_size, "available"),
        "spot-xs": Scene(SPOT, "spot-xs", "1988-07-18T00:00:00Z", None, (*big, big[0]),
                         str(spot), spot.stat().st_size, "available"),
    }  # fmt: skip
    tried = ["cbers4a-wpm-pan"]
    request = {"schema_version": "1.0.0", "lot_id": "lote-teste", "epoch": [1964, 1967],
               "photos": [{"photo_id": TARGET, "area": {"kind": "bbox", "bounds": area},
                           "uncertainty_m": 0.0, "exclude_sources": tried}]}  # fmt: skip
    found: dict[str, Any] = {"manifest": manifest, "root": root, "rounds": []}
    for number in (1, 2):
        tmp = tmp_path / f"rodada-{number}"
        search = _round(tmp, pair, request, scenes)
        options = {"request": str(tmp / "pedido.json"), "profile": str(PROFILE),
                   "manifest": str(manifest), "recipes": str(RECIPES), "root": root,
                   "out": str(root / "alternativas" / f"rodada-{number}"),
                   "no_bridge": True}  # fmt: skip
        report, code = ar.prepare_file(search, options)
        assert code == ar.OK, report
        derived = Path(options["out"]) / "manifest.json"
        verdicts = _matched(tmp, derived, root, report["pairs"])
        found["rounds"].append((tmp, search, derived, verdicts, report))
        args = [
            str(tmp / "pedido.json"),
            "--search",
            str(search),
            "--out",
            str(tmp / "proximo.json"),
        ]
        code, answer = run(*args, "--manifest", str(derived), "--verdicts", str(verdicts),
                           command="reference-next")  # fmt: skip
        found[f"next-{number}"] = (code, answer)
        if code == 0:
            request = _load(tmp / "proximo.json")
    return found


def test_the_cascade_goes_from_the_landsat_to_the_spot_and_keeps_the_accepted(
    tmp_path: Path, cascade: dict[str, Any]
) -> None:
    first, second = cascade["rounds"]
    assert first[4]["prepared"][0]["source_id"] == "landsat-tm"
    code, answer = cascade["next-1"]
    assert code == 0, answer
    (photo,) = answer["photos"]
    assert photo["exclude_sources"] == ["cbers4a-wpm-pan", "landsat-tm"]
    assert second[4]["prepared"][0]["source_id"] == "spot-xs"  # step 4, the TM excluded
    code, answer = cascade["next-2"]
    assert code == 3 and answer["photos"] == [] and answer["written"] is None
    assert answer["dropped"][0]["reason"].startswith("aceita pelo SGV")
    out = tmp_path / "cascata.json"
    rounds = [a for r in (first, second) for a in ("--round", str(r[2]), str(r[3]))]
    code, report = run(str(first[0] / "pedido.json"), *rounds, "--out", str(out),
                       command="reference-cascade")  # fmt: skip
    assert code == 0, report
    document = _load(out)
    jsonschema.validate(document, _load(SEARCH / "reference-cascade.schema.json"))
    (row,) = document["photos"]
    assert [a["source_id"] for a in row["attempts"]] == ["landsat-tm", "spot-xs"]
    assert row["attempts"][0]["verdict"] != "accepted"
    assert row["chosen"]["source_id"] == "spot-xs" and row["chosen"]["verdict"] == "accepted"
    assert row["chosen"]["pair_id"] == f"{POSITIVE}-spot-xs"
    assert document["summary"]["by_source"] == {"spot-xs": 1}


def test_the_next_round_refuses_inputs_that_do_not_belong_together(
    tmp_path: Path, cascade: dict[str, Any]
) -> None:
    first, second = cascade["rounds"]
    base = [str(first[0] / "pedido.json"), "--out", str(tmp_path / "x.json")]
    for extra in (
        ["--search", str(second[1])],  # the search of another request
        ["--search", str(first[1]), "--manifest", str(first[2])],  # verdicts missing
        ["--search", str(first[1]), "--manifest", str(cascade["manifest"]),
         "--verdicts", str(first[3])],  # the verdicts of another manifest
    ):  # fmt: skip
        code, answer = run(*base, *extra, command="reference-next")
        assert code == 1, (extra, answer)
    code, answer = run(str(first[0] / "pedido.json"), "--round", "-", str(first[3]),
                       "--out", str(tmp_path / "c.json"), command="reference-cascade")  # fmt: skip
    assert code == 1, answer


def test_the_verdicts_of_two_matchers_over_the_same_pairs_count_together(
    tmp_path: Path, cascade: dict[str, Any]
) -> None:
    """EPIC-112 (ADR-074): when the semi-dense matcher tries again the pairs the sparse one
    left, a photo either of them had accepted is not looked for any more; alone, the
    rejection sends it on. `reference-request` does the same with the lot's own pairs."""
    second = cascade["rounds"][1]
    strict = _load(SGV / "examples/sgv-profile.example.json")
    strict["hard_limits"]["min_inliers"] = 100000
    (tmp_path / "estrito.json").write_text(json.dumps(strict), encoding="utf-8")
    rejected = tmp_path / "rejeitados"
    verify = [str(second[2]), "--candidates", str(second[0] / "candidatos")]
    verify += ["--sgv-profile", str(tmp_path / "estrito.json"), "--out", str(rejected)]
    run(*verify, "--root", str(cascade["root"]), command="georef-verify")
    base = [str(second[0] / "pedido.json"), "--search", str(second[1])]
    base += ["--manifest", str(second[2]), "--verdicts", str(rejected)]
    code, answer = run(*base, "--out", str(tmp_path / "a.json"), command="reference-next")
    assert code == 0 and len(answer["photos"]) == 1, answer
    both = [*base, "--verdicts", str(second[3])]
    code, answer = run(*both, "--out", str(tmp_path / "b.json"), command="reference-next")
    assert code == 3 and answer["dropped"][0]["reason"].startswith("aceita pelo SGV")
    lot = tmp_path / "lot-results.json"
    row = {"image_id": TARGET, "usable": False, "direct_status": "rejected"}
    lot.write_text(json.dumps({"lot_id": "lote-teste", "photos": [row]}), encoding="utf-8")
    ask = [str(lot), "--manifest", str(second[2]), "--verdicts", str(rejected)]
    code, answer = run(*ask, "--out", str(tmp_path / "c.json"), command="reference-request")
    assert code == 0, answer
    ask += ["--verdicts", str(second[3])]
    code, answer = run(*ask, "--out", str(tmp_path / "d.json"), command="reference-request")
    assert code == 3 and answer["photos"] == []


def test_the_lot_scripts_put_the_semi_dense_matcher_after_the_sparse_one() -> None:
    """EPIC-112: both scripts escalate from the sparse run and its verdicts, only when the
    operator gives the pack; the cascade passes both verdict folders on; every command is in
    the CLI contract and every file they name exists."""
    contract = _load(next((ROOT / "contracts/contexts/operator_experience/cli").glob("*/cli.json")))
    flat = (ROOT / "infra/lots/lote-completar.ps1").read_text(encoding="utf-8")
    called = set(re.findall(r'Ops "([a-z-]+)"', flat))
    assert called and all(f"ops {c}" in contract["local_commands"] for c in called)
    for name in ("lote-operacional", "lote-cascata"):
        script = (ROOT / f"infra/lots/{name}.ps1").read_text(encoding="utf-8-sig")
        called = set(re.findall(r'Ops "([a-z-]+)"', script))
        assert "georef-escalate" in called
        assert all(f"ops {c}" in contract["local_commands"] for c in called), called
        assert '"--classic", $Cand, "--verdicts", $Vered, "--profile", $PerfilLoftr' in script
        assert "if ($PackLoftr) {" in script and '[string]$PackLoftr = ""' in script
        for path in re.findall(r'"((?:infra|contracts)\\[^"$]+\.json)"', script):
            assert (ROOT / path.replace("\\", "/")).is_file(), path
    assert '$Julgados += @("--verdicts", $VeredL)' in script
    assert "busca-espacotemporal-0.5.0.json" in script


def test_the_cascade_script_delivers_what_the_neighbour_check_chose() -> None:
    """EPIC-112 Lote 3: every delivered attempt goes to the check, a photo that disagrees goes
    back to the loop, and `entrega\\final` follows the last check."""
    script = (ROOT / "infra/lots/lote-cascata.ps1").read_text(encoding="utf-8-sig")
    assert script.count('$Tentativas += @("--attempt", ') == 4
    assert '"--profile", $PerfilVizinhas, "--out", $Conferida.arquivo' in script
    assert script.index("$Atual = Conferir") < script.index("$null = Conferir")
    assert "$de = $achada.attempt" in script
