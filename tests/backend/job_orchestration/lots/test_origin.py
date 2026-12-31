"""EPIC-049 (ADR-090): where each GeoTIFF of a finished lot came from, in the folder and kept."""

import json

import jsonschema
import psycopg
import pytest
from dsgeorref.contexts.artifact_provenance.adapters.provenance.tracing import beside
from dsgeorref.contexts.job_orchestration.adapters.lots import delivery, output
from dsgeorref.contexts.job_orchestration.adapters.lots.process import ROOT
from dsgeorref.contexts.job_orchestration.adapters.lots.results_http import origin_view
from dsgeorref.contexts.job_orchestration.application.lots.keeping import LotKeeper

SCHEMA = json.loads(
    (
        ROOT / "contracts/contexts/artifact_provenance/dat/proveniencia-e-lineage-de-artefatos"
        "/provenance.schema.json"
    ).read_text(encoding="utf-8")
)
SCENE = "CBERS_4A_WPM_20200608_207_135_L4_BAND0.tif"


def _sha(letter):
    return letter * 64


def _document(operation, items, inputs, runner, policies):
    made = {
        "schema_version": "1.0.0",
        "artifact_set": {
            "id": f"{operation}-par", "project": "lote", "retention": "project",
            "items": [{"name": n, "media_type": "application/json", "sha256": s}
                      for n, s in items],
        },
        "inputs": [{"role": r, "name": n, "sha256": s, "origin": {"kind": k, "id": i}}
                   for r, n, s, k, i in inputs],
        "activity": {"operation": operation, "started_at": "2026-12-29T03:00:00Z",
                     "ended_at": "2026-12-29T03:01:00Z", "job": None,
                     "runner": {"runner_version": "1.0.0", "precision": "fp32", "seed": None,
                                "preprocessing": [], **runner}},
        "policies": [{"kind": k, "id": i, "version": v, "sha256": s} for k, i, v, s in policies],
        "outcome": {"status": "succeeded", "verdict": None},
    }  # fmt: skip
    jsonschema.validate(made, SCHEMA)
    return made


def _render(candidate):
    return _document(
        "render",
        [("a_georref.tif", _sha("1"))],
        [("target", "a.tif", _sha("a"), "asset", "a"),
         ("candidate", "loftr/par.json", candidate, "artifact_set", "georeference-par"),
         ("verdict", "vereditos/par.json", _sha("9"), "artifact_set", "georeference-par"),
         ("dem_tile", "fathomdem/s18w050", _sha("d"), "external", "fathomdem:s18w050")],
        {"runner_id": "render-cog", "kind": "classic", "model": None,
         "device": {"kind": "cpu", "name": None}, "libraries": {"dsgeorref": "b" * 40}},
        [("output_profile", "saida-cog-historica", "0.2.0", _sha("2")),
         ("dem_license", "CC-BY-NC-SA-4.0", "fathomdem-1-arcsec", _sha("3"))],
    )  # fmt: skip


def _matching(candidate, by="loftr", device="cuda", libraries=None):
    return _document(
        "georeference",
        [("candidatos/par.json", candidate), ("vereditos/par.json", _sha("9"))],
        [("target", "a.tif", _sha("a"), "asset", "a"),
         ("reference", SCENE, _sha("c"), "asset", "cbers")],
        {"runner_id": by, "kind": "model", "device": {"kind": device, "name": None},
         "model": {"name": f"{by}-onnx", "version": "1.0.0", "sha256": _sha("e"),
                   "license": "Apache-2.0"},
         "libraries": libraries or {"onnxruntime": "1.26.0+cuda"}},
        [("matching_profile", "ia-loftr", "0.1.0", _sha("4"))],
    )  # fmt: skip


def _write(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


@pytest.fixture
def ended(desk):
    """A lot of three photos: `a` whole, `b` without its records and `c` without a GeoTIFF."""
    row = desk.create()
    folder = desk.around.output / row["id"].hex
    photos = [{"name": n, "georeferenced": geo and {"file": f"{n}.tif", "path": f"/x/{n}.tif"},
               "original": {"file": f"{n}.TIF", "path": None},
               "reason": None if geo else {"code": "rejected", "text": ""}}
              for n, geo in (("a", True), ("b", True), ("c", False))]  # fmt: skip
    _write(folder / "entrega/fotos.json",
           {"schema_version": "1.1.0", "photos": photos,
            "summary": {"georeferenced": 2, "not_georeferenced": 1}})  # fmt: skip
    _write(folder / "entrega/pacote.json",
           {"schema_version": "1.1.0", "left_out": [
               {"kind": "reference", "name": SCENE, "sha256": _sha("c"),
                "origin": "INPE", "license": "CC-BY-SA-4.0"}]})  # fmt: skip
    _write(folder / "entrega/relatorios/a_georref.provenance.json", _render(_sha("7")))
    with desk.uow() as store:
        now = store.now()
        begun = {"state": "running", "started_at": now, "output_path": str(folder)}
        lot = store.update(store.get(row["id"], lock=True), begun)
        store.update(lot, {"state": "succeeded", "finished_at": now})
    return row["id"], folder


def _origin(folder, name="a"):
    return next(p["origin"] for p in delivery.photos(str(folder)) if p["name"] == name)


def test_a_photo_says_what_it_was_made_from(ended):
    _lot, folder = ended
    _write(folder / "entrega/relatorios/a_georref.matching.provenance.json", _matching(_sha("7")))
    found = _origin(folder)
    assert found["program"] == "b" * 40 and found["at"] == "2026-12-29T03:01:00Z"
    assert found["matching"] == {"by": "loftr", "version": "1.0.0", "device": "cuda",
                                 "at": "2026-12-29T03:01:00Z"}  # fmt: skip
    links = {(k["step"], k["role"]): k for k in found["links"]}
    assert set(links) == {
        ("georeference", "target"), ("georeference", "reference"), ("georeference", "model"),
        ("georeference", "matching_profile"), ("render", "target"), ("render", "dem_tile"),
        ("render", "output_profile"),
    }  # fmt: skip
    scene = links["georeference", "reference"]
    assert (scene["name"], scene["origin"], scene["license"]) == (SCENE, "INPE", "CC-BY-SA-4.0")
    assert links["render", "dem_tile"]["license"] == "CC-BY-NC-SA-4.0"
    assert _origin(folder, "b") is None and _origin(folder, "c") is None
    assert set(origin_view(found)) == {"links", "matching", "madeAt", "program"}


def test_a_lot_of_before_is_looked_for_in_its_cascades_and_nothing_is_made_up(ended):
    _lot, folder = ended
    assert _origin(folder)["matching"] is None  # said to be missing
    round_0 = folder / "cascata/rodada-0"
    # the same pair was tried twice, and only one of the candidates is the one of the GeoTIFF
    other = _matching(_sha("6"), by="disk-lightglue")
    _write(round_0 / "proveniencia/provenance/georeference-par.json", other)
    assert _origin(folder)["matching"] is None
    old = _matching(_sha("7"), device="cpu", libraries={"opencv": "5.1.0"})
    _write(round_0 / "proveniencia-loftr/provenance/georeference-par.json", old)
    found = _origin(folder)["matching"]
    assert found["by"] == "loftr" and found["device"] is None  # those records always said `cpu`
    # the lot ran before, and only its record was written after
    late = _matching(_sha("7"), device="cpu", libraries={"onnxruntime": "1.26.0+cuda"})
    _write(round_0 / "proveniencia-loftr/provenance/georeference-par.json", late)
    assert _origin(folder)["matching"]["device"] == "cuda"
    (folder / "entrega/relatorios/a_georref.provenance.json").write_text('{"activity": {}}')
    assert _origin(folder) is None  # and the lot still opens


def test_the_matching_goes_with_the_delivery(tmp_path):
    lot, final = tmp_path, tmp_path / "cascata/entrega/final"
    _write(final / "a_georref.provenance.json", _render(_sha("7")))
    _write(final / "b_georref.provenance.json", _render(_sha("8")))
    where = lot / "cascata/ajuste-1/proveniencia-loftr/provenance/georeference-par.json"
    _write(where, _matching(_sha("7")))
    assert beside(final, lot / "cascata") == [("a_georref.matching.provenance.json", where)]


def test_what_was_used_is_known_by_its_sha_256_after_the_folder_is_gone(desk, ended):
    lot, folder = ended
    _write(folder / "entrega/relatorios/a_georref.matching.provenance.json", _matching(_sha("7")))
    keeper = LotKeeper(desk.uow, delivery, output.photos)
    keeper.lot(lot)

    def used(sha):
        with psycopg.connect(desk.dsn) as c:
            return c.execute(
                "SELECT lot_id, photo, step, role, name FROM jobs.lot_origins WHERE sha256 = %s"
                " ORDER BY step",
                (sha,),
            ).fetchall()

    assert used(_sha("c")) == [(lot, "a", "georeference", "reference", SCENE)]
    assert [row[2] for row in used(_sha("a"))] == ["georeference", "render"]
    folder.rename(folder.with_name("outra"))
    kept = {p["name"]: p["origin"] for p in keeper.photos(lot)}
    assert kept["a"]["matching"]["by"] == "loftr" and kept["b"] is None
    with desk.uow() as store:
        store.forget(lot)
    assert used(_sha("c")) == []
