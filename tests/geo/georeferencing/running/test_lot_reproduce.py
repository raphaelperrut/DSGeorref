"""EPIC-049 Lote 2 (ADR-090 D4 to D6): the package of a lot, and its photos done again from it."""

import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

import jsonschema
import pytest
import rasterio
from conftest import POSITIVE, ROOT, build_corpus, make_project, run
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import reproduction_package
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.reproducing import PROFILE, REPORT
from dsgeorref_geo.contexts.geometric_quality.domain.corpus import reproduction as rp
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.records import CorpusError

GEO = ROOT / "contracts/contexts/georeferencing/geo"
SGV = ROOT / "infra/quality-profiles/official/profiles/sgv-aerofoto-historica@0.3.0.json"
CONTRACT = ROOT / "contracts/contexts/artifact_provenance/dat/pacote-de-reproducao"
OUTPUT = GEO / "saida-cog/examples/output-profile-0.2.0.example.json"
MATCHING = GEO / "correspondencias-e-homografia/examples/matching-profile.example.json"
MASK = GEO / "mascara-analitica/examples/mask-profile.example.json"
STEM = "faixa-a-alvo-1"


def _json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _zip(path, items):
    with zipfile.ZipFile(path, "w") as archive:
        for name, item in items:
            archive.writestr(name, item if isinstance(item, bytes) else item.read_bytes())
    return path


@pytest.fixture(scope="module")
def lot(tmp_path_factory, pair):
    """The folder of a lot as the scripts leave it, with one photo delivered."""
    base = tmp_path_factory.mktemp("lote")
    manifest, corpus_root = build_corpus(base, pair)
    folder = base / "Lote 1"
    turn = folder / "cascata/rodada-0"
    turn.mkdir(parents=True)
    ours = shutil.copy(manifest, turn / "manifesto.json")
    common = [str(ours), "--root", str(corpus_root), "--pair", POSITIVE]
    masks = ["--mask-profile", str(MASK), "--out", str(turn / "mascaras")]
    code, report = run(*common, *masks, command="georef-masks")
    assert code == 0, report
    match = ["--profile", str(MATCHING), "--out", str(turn / "ia")]
    code, report = run(*common, *match, "--masks", str(turn / "mascaras"))
    assert code == 0, report
    where = ["--candidates", str(turn / "ia"), "--masks", str(turn / "mascaras")]
    judge = ["--sgv-profile", str(SGV)]
    judge += ["--out", str(turn / "vereditos")]
    args = [str(ours), "--root", str(corpus_root), *where, *judge]
    code, report = run(*args, command="georef-verify")
    assert code == 0, report
    project = make_project(base, turn / "ia")
    # hills of 140 m and a tilt of 7° would not make an orthophoto; here they have to
    limits = _json(project)
    limits["ortho"]["relief"]["min_m"], limits["ortho"]["camera"]["max_tilt_deg"] = 50, 10
    project.write_text(json.dumps(limits), encoding="utf-8")
    (turn / f"ia/{POSITIVE}.camera.json").unlink()
    code, report = run(str(turn / "ia"), "--project", str(project), command="camera-fit")
    assert code == 0, report
    found = ["--candidates", str(turn / "ia"), "--verdicts", str(turn / "vereditos")]
    render = ["--output-profile", str(OUTPUT), "--project", str(project)]
    final = folder / "cascata/entrega/final"
    code, report = run(*common, *found, *render, "--out", str(final), command="georef-render")
    assert code == 0 and report["products"][POSITIVE]["product"] == "orthophoto", report
    (folder / "cascata/completar.json").write_text(json.dumps({"Projeto": str(project)}))
    reports = folder / "entrega/relatorios"
    reports.mkdir(parents=True)
    (folder / "entrega/georreferenciadas").mkdir()
    shutil.copy(final / f"{STEM}_georref.provenance.json", reports)
    shutil.copy(final / f"{STEM}_georref_epsg_4674.tif", folder / "entrega/georreferenciadas")
    record = _json(reports / f"{STEM}_georref.provenance.json")
    photo = next(i for i in record["inputs"] if i["role"] == "target")
    (folder / "entrega/pacote.json").write_text(json.dumps({"left_out": [
        {"kind": "photograph", "name": photo["name"], "sha256": photo["sha256"],
         "origin": "Voo de teste", "license": "não informado"}]}))  # fmt: skip
    return folder, corpus_root


@pytest.fixture(scope="module")
def package(lot, tmp_path_factory):
    document, items = reproduction_package.items(lot[0], "Campo Grande Lote 1")
    return _zip(tmp_path_factory.mktemp("pacote") / "lote.zip", items), document


def again(package, lot, out, *extra):
    args = [str(package), "--photos", str(lot[1] / "alvos"), "--out", str(out), *extra]
    return run(*args, command="lot-reproduce")


def test_manifest_lineage_reproduction_bundle(lot, package, tmp_path):
    """REQ-PROV-001: the result names what made it, the package has it all but the images, and
    from it the very same GeoTIFF comes out."""
    path, document = package
    jsonschema.validate(document, _json(CONTRACT / "lot-reproduction.schema.json"))
    (photo,) = document["photos"]
    record = _json(lot[0] / f"entrega/relatorios/{STEM}_georref.provenance.json")
    made = {i["name"]: i["sha256"] for i in record["artifact_set"]["items"]}
    assert photo["delivered"]["sha256"] == made[photo["delivered"]["name"]]
    needs = {n["role"]: n for n in document["needs"]}
    assert needs["target"]["origin"] == "Voo de teste" and set(needs) == {
        "target",
        "reference",
        "dem_tile",
    }
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        assert names == {"LEIA-ME.txt", "reproducao.json", *(f["name"] for f in document["files"])}
        assert not [n for n in names if n.endswith((".tif", ".onnx"))]  # no image, and no weights
        for file in document["files"]:
            assert hashlib.sha256(archive.read(file["name"])).hexdigest() == file["sha256"]
    before = {p: p.stat().st_mtime_ns for p in lot[0].rglob("*")}
    code, report = again(path, lot, tmp_path / "refeito")
    assert code == 0 and report["ok"], report
    (row,) = report["photos"]
    assert row["image"]["class"] == "identical"
    assert row["image"]["sha256"] == photo["delivered"]["sha256"]
    assert row["image"]["environment"]["changed"] == {} and "matching" not in row
    assert {p: p.stat().st_mtime_ns for p in lot[0].rglob("*")} == before  # nothing was touched


def test_each_level_says_how_alike_it_is_and_nothing_made_again_stays(lot, package, tmp_path):
    """The replay of REQ-SDR-004 (its promotion is of another epic): the environment is kept,
    each level says how alike it is by what the profile lets through, and what was made again
    does not stay."""
    path, _ = package
    out = tmp_path / "refeito"
    scenes = ["--matching", "--scenes", str(lot[1])]
    code, report = again(path, lot, out, *scenes)
    assert code == 0, report
    schema = _json(CONTRACT / "reproduction-report.schema.json")
    jsonschema.validate(report, schema)
    (row,) = report["photos"]
    found = row["matching"]
    assert (found["class"], found["p95_m"], found["same_mask"]) == ("identical", 0.0, True)
    assert found["environment"]["recorded"]["opencv"] and found["environment"]["changed"] == {}
    assert report["summary"]["matching"]["identical"] == 1
    assert [p.name for p in out.rglob("*") if p.is_file()] == [REPORT]  # only the report stays
    kept = tmp_path / "guardado"  # with the terrain in another folder, as on another computer
    dem = shutil.copytree(lot[0].parent / "mdt", tmp_path / "terreno")
    assert again(path, lot, kept, "--keep", "--dem", str(dem))[0] == 0
    assert list(kept.rglob("*_epsg_4674.tif")) and not (kept / "arquivos").exists()
    # what serves at each level is of the profile, and the image never has a tolerance
    profile = rp.parse_reproduction_profile(_json(PROFILE))
    assert profile.holds("matching", "close") and not profile.holds("matching", "different")
    assert not profile.holds("image", "different") and not profile.holds("image", "not_done")
    for level, wrong in (("image", ["close"]), ("matching", ["different"]), ("image", [])):
        document = _json(PROFILE)
        document["accepted"][level] = wrong
        with pytest.raises(CorpusError):
            rp.parse_reproduction_profile(document)


def test_how_far_apart_two_matchings_put_the_photo():
    profile = rp.parse_reproduction_profile(_json(PROFILE))
    here = {"status": "estimated", "failure": None, "reference": {"crs": "EPSG:32722"},
            "target": {"width": 5000, "height": 5000},
            "homography": [[2.5, 0, 700000.0], [0, -2.5, 8000000.0], [0, 0, 1.0]]}  # fmt: skip

    def moved(metres):
        return here | {"homography": [[2.5, 0, 700000.0 + metres], *here["homography"][1:]]}

    assert rp.compared(here, here, profile)["class"] == "identical"
    near, far = (rp.compared(here, moved(m), profile) for m in (3.0, 9.0))
    assert (near["class"], near["median_m"], far["class"]) == ("close", 3.0, "different")
    lost = here | {"status": "failed", "failure": {"code": "too_few_correspondences"}}
    assert rp.compared(here, lost, profile)["why"] == "too_few_correspondences"
    other = here | {"reference": {"crs": "EPSG:32721"}}
    assert rp.compared(here, other, profile)["why"] == "other_crs"


def test_what_is_missing_or_changed_is_said_and_stops_only_that_photo(lot, package, tmp_path):
    path, document = package
    empty = tmp_path / "vazia"
    empty.mkdir()
    args = [str(path), "--photos", str(empty), "--out", str(tmp_path / "a")]
    code, report = run(*args, command="lot-reproduce")
    assert code == 3 and report["photos"][0]["image"]["class"] == "not_done"
    assert "não está nas pastas informadas" in report["photos"][0]["image"]["why"]
    (empty / f"{STEM}.tif").write_bytes(b"outra coisa")
    args[-1] = str(tmp_path / "b")
    assert "outro conteúdo" in run(*args, command="lot-reproduce")[1]["photos"][0]["image"]["why"]
    code, report = again(path, lot, tmp_path / "c", "--matching")  # the scene was not given
    assert code == 3 and report["photos"][0]["image"]["class"] == "identical"
    assert report["photos"][0]["matching"]["class"] == "not_done"
    (tmp_path / "cheia/pacote").mkdir(parents=True)
    (tmp_path / "cheia/pacote/minha.txt").write_text("x")
    assert again(path, lot, tmp_path / "cheia")[0] == 1
    assert again(path, lot, tmp_path / "d", "--photo", "não existe")[0] == 1
    assert (tmp_path / "cheia/pacote/minha.txt").is_file()

    def changed(change):
        with zipfile.ZipFile(path) as archive:
            files = {n: archive.read(n) for n in archive.namelist()}
        change(files)
        return _zip(tmp_path / "mexido.zip", files.items())

    verdict = next(f["name"] for f in document["files"] if f["name"].endswith("verify.json"))
    code, report = again(changed(lambda f: f.update({verdict: b"{}"})), lot, tmp_path / "e")
    assert code == 1 and "mudou depois" in report["problems"][0]

    def out_of_it(files):
        told = json.loads(files["reproducao.json"])
        told["files"][0]["name"] = "../fora.json"
        files["reproducao.json"] = json.dumps(told).encode()

    assert again(changed(out_of_it), lot, tmp_path / "f")[0] == 1
    assert not list(tmp_path.rglob("fora.json"))


def test_a_file_that_is_not_the_same_is_compared_pixel_by_pixel(lot, package, tmp_path):
    """Another way to compress the same picture is not another picture."""
    _path, document = package
    delivered = tmp_path / "entrega"
    delivered.mkdir()
    name = document["photos"][0]["delivered"]["name"]

    def told(change):
        with rasterio.open(lot[0] / f"entrega/georreferenciadas/{name}") as src:
            data, profile = src.read(), src.profile
        change(data)
        with rasterio.open(delivered / name, "w", **profile | {"compress": "lzw"}) as dst:
            dst.write(data)
        mine = json.loads(json.dumps(document))
        mine["photos"][0]["delivered"]["sha256"] = _sha(delivered / name)
        buffer = io.BytesIO(json.dumps(mine).encode())
        _, items = reproduction_package.items(lot[0], "x")
        items = [(n, buffer.getvalue() if n == "reproducao.json" else p) for n, p in items]
        return _zip(tmp_path / "outro.zip", items)

    pack = told(lambda data: None)
    image = again(pack, lot, tmp_path / "a", "--delivered", str(delivered))[1]["photos"][0]["image"]
    assert image["class"] == "same_pixels" and image["pixels_differ"] == 0
    code, report = again(pack, lot, tmp_path / "b")  # nothing to compare it with
    assert code == 3 and report["photos"][0]["image"]["why"] == "not_the_same_file"

    def other(data):
        data[0, 100:110, 100:110] ^= 1

    code, report = again(told(other), lot, tmp_path / "c", "--delivered", str(delivered))
    image = report["photos"][0]["image"]
    assert code == 3 and image["class"] == "different" and 0 < image["pixels_differ"] < 0.01


def test_a_photo_without_its_files_stays_out_and_the_reason_is_told(lot, tmp_path):
    folder = tmp_path / "Lote 1"
    shutil.copytree(lot[0], folder)
    (candidate,) = folder.glob(f"cascata/rodada-0/ia/{POSITIVE}.json")
    candidate.write_text(candidate.read_text() + " ")
    document, items = reproduction_package.items(folder, "x")
    assert items == [] and document["photos"] == []
    assert document["left_out"] == [
        {"name": STEM, "reason": "o casamento não está mais na pasta do lote"}
    ]
    shutil.rmtree(folder / "cascata")
    assert reproduction_package.items(folder, "x")[0]["left_out"][0]["name"] == STEM
