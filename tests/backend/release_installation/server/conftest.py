"""An installation of its own for each test, on this computer's PostgreSQL."""

import os
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo


@pytest.fixture
def postgres():
    """This computer's PostgreSQL and a name of its own, dropped at the end."""
    dsn = os.environ.get("IDENTITY_TEST_DSN")
    if not dsn:
        pytest.skip("IDENTITY_TEST_DSN not set")
    given, name = conninfo_to_dict(dsn), f"servidor_{uuid.uuid4().hex[:10]}"
    yield SimpleNamespace(
        name=name,
        port=int(given.get("port", 5432)),
        user=given["user"],
        password=given.get("password", ""),
        dsn=make_conninfo(dsn, dbname="postgres"),
    )
    with psycopg.connect(make_conninfo(dsn, dbname="postgres"), autocommit=True) as c:
        for command in ("DROP DATABASE IF EXISTS {} WITH (FORCE)", "DROP ROLE IF EXISTS {}"):
            c.execute(sql.SQL(command).format(sql.Identifier(name)))


@pytest.fixture
def options(tmp_path, postgres):
    for name in ("mdt", "disk", "loftr"):
        (tmp_path / name).mkdir()
    (tmp_path / "brasil.tif").write_bytes(b"tif")
    given = {
        "language": "pt-BR",
        "host": "servidor-geo",
        "port": 8443,
        "output": tmp_path / "saida",
        "analysis": tmp_path / "analise",
        "mosaic": tmp_path / "brasil.tif",
        "terrain": tmp_path / "mdt",
        "sparse-model": tmp_path / "disk",
        "semidense-model": tmp_path / "loftr",
        "administrator": "admin",
        "postgres-port": postgres.port,
        "postgres-user": postgres.user,
        "database": postgres.name,
    }
    return SimpleNamespace(folder=tmp_path / "servidor", given=given, postgres=postgres)
