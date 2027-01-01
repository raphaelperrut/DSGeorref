"""A lot made outside the server appears in it, and nothing of it is changed (ADR-091)."""

import io
import json
import os
from types import SimpleNamespace

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.lots import reviewed
from dsgeorref.contexts.job_orchestration.adapters.lots.importing import ImportRefused, examine
from dsgeorref.contexts.job_orchestration.adapters.lots.output import renders
from dsgeorref.contexts.job_orchestration.adapters.lots.postgres import PostgresLotUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.lots.removing import measure, remove
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref.contexts.operator_experience.adapters.cli import ops_server
from dsgeorref.contexts.release_installation.adapters.server import importing
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

CAMERA, TERRAIN = "a" * 64, "b" * 64


def _write(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


@pytest.fixture
def outside(tmp_path):
    """Two photos that `cascata` delivered; `cascata-2`, later, only tried one again."""
    lot, photos = tmp_path / "AST10_CG_resultados", tmp_path / "fotos"
    photos.mkdir()
    for k, name in enumerate(("a", "b")):
        (photos / f"{name}.tif").write_bytes(b"x")
        final = lot / "cascata/entrega/final"
        _write(final / f"{name}_georref.render.json", {})
        ended = {"activity": {"ended_at": f"2026-12-25T0{k + 1}:00:00+00:00"}}
        _write(final / f"{name}_georref.provenance.json", ended)
        fitted = {"camera_profile": {"sha256": CAMERA}, "dem": {"mirror_sha256": TERRAIN}}
        _write(lot / f"cascata/rodada-0/ia/{name}.camera.json", fitted)
    _write(lot / "cascata-2/entrega/final/b_georref.render.json", {})
    assets = [{"role": "target", "gsd_m": 2.54}] * 2 + [{"role": "reference"}]
    _write(lot / "cascata/rodada-0/manifesto.json", {"assets": assets})
    _write(lot / "cascata/pedido.json", {"epoch": [1960, 1969]})
    return lot, photos


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in [n for n in os.environ if n.startswith("DSGEOREF_")]:
        monkeypatch.delenv(name)
    yield
    for name in [n for n in os.environ if n.startswith("DSGEOREF_")]:
        del os.environ[name]


@pytest.fixture
def server(options, outside, monkeypatch):
    """An installed server with one project, and an exporter that does what the script does."""
    env = {ops_server.ADMIN_PASSWORD: "uma senha de teste",
           ops_server.POSTGRES_PASSWORD: options.postgres.password}  # fmt: skip
    given = [x for name, value in options.given.items() for x in (f"--{name}", str(value))]
    argv = ["ops", "server-setup", str(options.folder), *given, "--json"]
    assert cli.main(argv, env=env, out=io.StringIO(), err=io.StringIO()) == 0
    dsn = make_conninfo(options.postgres.dsn, dbname=options.postgres.name)
    with psycopg.connect(dsn) as c:
        c.execute("INSERT INTO workspace.projects (id, name, revision, created_at, updated_at)"
                  " VALUES (gen_random_uuid(), 'Campo Grande', 1, now(), now())")  # fmt: skip
    exported = []

    def export(output):
        exported.append(output)
        order = json.loads((output / "pedido.json").read_text())
        came = order["FotosOriginais"]
        photos = [
            {
                "name": n,
                "reason": None,
                "original": {"file": f"{n}.tif", "path": f"{came}/{n}.tif"},
                "georeferenced": {"file": f"georreferenciadas/{n}.tif"},
            }
            for n in "ab"
        ]
        summary = {"photos": 2, "georeferenced": 2, "not_georeferenced": 0}
        table = {"schema_version": "1.1.0", "summary": summary, "photos": photos}
        _write(output / "entrega/fotos.json", table)
        rows = [{"properties": {"name": n, "verdict": v}}
                for n, v in (("a", "accepted"), ("b", "reviewable"))]  # fmt: skip
        _write(output / "entrega/fotos.geojson", {"features": rows})
        return True

    monkeypatch.setattr(reviewed, "export", export)
    lot, photos = outside

    def bring(**changed):
        asked = {"project": "Campo Grande", "name": "AST10-CG", "photos": str(photos)} | changed
        more = [x for k, v in asked.items() for x in (f"--{k}", v)]
        err = io.StringIO()
        argv = ["ops", "server-import", str(options.folder), str(lot), *more]
        return cli.main(argv, env={}, out=io.StringIO(), err=err), err.getvalue()

    def lots():
        with psycopg.connect(dsn, row_factory=dict_row) as c:
            return c.execute("SELECT * FROM jobs.lots ORDER BY arrival").fetchall()

    return SimpleNamespace(
        bring=bring, lots=lots, exported=exported, dsn=dsn, folder=options.folder
    )


def _there(folder):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in folder.rglob("*") if p.is_file()}


def test_a_lot_made_outside_enters_finished_and_nothing_of_it_changes(server, outside):
    lot, _photos = outside
    before = _there(lot)
    code, said = server.bring()
    assert code == 0 and "Pronto: 2 fotos, 1 para revisar. Abra https://servidor-geo:8443/" in said
    assert "projeto da câmera não foi achado" in said
    after = _there(lot)
    assert before.items() <= after.items()
    made = {p.relative_to(lot).as_posix() for p in after.keys() - before.keys()}
    entrega = {"entrega/fotos.json", "entrega/fotos.geojson"}
    assert made == {"pedido.json", "cascata/completar.json"} | entrega
    (row,) = server.lots()
    assert (row["state"], row["name"], row["photos"], row["delivered"]) == (
        *("succeeded", "AST10-CG"), 2, 2)  # fmt: skip
    assert (row["gsd_m"], row["decade"], row["started_at"], row["stages"]) == (2.54, 1960, None, [])
    assert row["finished_at"].isoformat().startswith("2026-12-2") and row["output_path"] == str(lot)
    name = f"lote-{row['id'].hex[-12:]}"  # by it the folder is known again if it is moved
    assert json.loads((lot / "cascata/completar.json").read_text())["Lote"] == name
    with psycopg.connect(server.dsn) as c:  # the history finds it with the folder gone too
        assert c.execute("SELECT georeferenced FROM jobs.lot_results").fetchall() == [(2,)]
    store = PostgresLotUnitOfWork(server.dsn)
    with store() as s:
        assert s.last_finished(9) == []  # it says nothing of how long a lot takes
    # the cascade that delivered is the one shown, and not the last one that ran
    assert {k: p.parents[2].name for k, p in renders(lot).items()} == dict.fromkeys("ab", "cascata")
    # deleting it in the system never takes its files
    assert measure(str(lot)) is None and remove(row, []) is False and _there(lot) == after
    code, said = server.bring(name="Outro")
    assert code == 1 and "já está no servidor" in said and len(server.lots()) == 1


def test_what_does_not_fit_is_refused_before_anything_is_written(server, outside):
    lot, photos = outside
    before = _there(lot)
    for changed, words in (
        ({"project": "Outro"}, "Não há projeto chamado Outro"),
        ({"cascade": "cascata-9"}, "Não há um lote pronto"),
        ({"photos": str(lot / "nada")}, "pasta das fotografias não existe"),
        ({"photos": str(lot)}, "2 fotografias do lote não estão em"),
        ({"name": "x" * 61}, "O valor de name não é aceito"),
        ({"gsd-m": "900"}, "O valor de gsdMeters não é aceito"),
        ({"camera": str(lot / "nada.json")}, "projeto da câmera não existe"),
    ):
        code, said = server.bring(**changed)
        assert code == 1 and words in said, (changed, said)
    _write(lot / "cascata/pedido.json", {})
    code, said = server.bring()
    assert code == 1 and "informe --decade" in said
    assert server.bring(decade="1960")[0] == 0
    assert len(server.lots()) == 1 and len(server.exported) == 1
    _write(lot / "pedido.json", {"Saida": str(lot), "Lote": "lote-0"})  # made by a server
    with pytest.raises(ImportRefused, match="import_made_here"):
        examine(lot, "cascata", photos)
    assert before.items() - {
        (lot / "cascata/pedido.json", before[lot / "cascata/pedido.json"])
    } <= (_there(lot).items())


def test_without_the_output_folder_nothing_enters_and_it_can_be_tried_again(
    server, outside, monkeypatch
):
    monkeypatch.setattr(reviewed, "export", lambda _output: False)
    code, said = server.bring()
    assert code == 1 and "não ficou pronta" in said and server.lots() == []
    monkeypatch.undo()


def test_the_camera_project_is_found_by_what_the_photos_used(tmp_path, monkeypatch):
    place = tmp_path / "projetos"
    for name in ("outro", "este"):
        _write(place / f"{name}.json", {"name": name})
    wanted = [{"camera": CAMERA, "terrain": TERRAIN}]

    def parsed(document):
        right = document["name"] == "este"
        return SimpleNamespace(camera_sha256=CAMERA, mirror_sha256=TERRAIN if right else "c" * 64)

    monkeypatch.setattr(importing, "import_module", lambda _n: SimpleNamespace(
        parse_georef_project=parsed))  # fmt: skip
    assert importing._camera(tmp_path, wanted, None) == (place / "este.json").resolve()
    assert importing._camera(tmp_path, [], None) is None
