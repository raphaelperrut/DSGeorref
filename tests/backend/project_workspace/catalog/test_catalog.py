"""STORY-0057: BC-003 persistence, catalog, lineage and safe navigation."""

import base64
import hashlib
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import psycopg
import pytest
from dsgeorref.contexts.project_workspace.adapters.catalog import filesystem
from dsgeorref.contexts.project_workspace.adapters.catalog.postgres import (
    PostgresCatalogStore,
    uuid7,
)
from dsgeorref.contexts.project_workspace.domain.catalog.model import (
    ArtifactItem,
    CatalogError,
    LineageParent,
    decode_entry,
    encode_entry,
    object_locator,
)

DIGEST = hashlib.sha256(b"imagem-1").hexdigest()
OTHER = hashlib.sha256(b"imagem-2").hexdigest()


def E(world, relative):
    return encode_entry(world.root, relative)


def fails(code, call, *args, **kwargs):
    with pytest.raises(CatalogError) as error:
        call(*args, **kwargs)
    assert error.value.code == code
    return error.value


def ready_asset(w, digest=DIGEST, entry="raster.tif", project=None):
    asset = w.catalog.ingest(project or w.project, w.root, E(w, entry), "raster.tif", digest, 10)
    return w.catalog.settle_asset(asset["id"], 1, "ready")


def test_req_dbschema_002(world):
    """Identifiers are UUIDv7: stable and ordered by creation."""
    ids = [uuid7() for _ in range(500)]
    assert all(identifier.version == 7 for identifier in ids)
    assert ids == sorted(ids, key=lambda identifier: identifier.int)
    first = world.catalog.ingest(world.project, world.root, E(world, "a.tif"), "a.tif", DIGEST, 10)
    second = world.catalog.ingest(world.project, world.root, E(world, "b.tif"), "b.tif", OTHER, 10)
    assert first["id"].int < second["id"].int


def test_req_dbschema_003(world):
    """Project scope is enforced by constraints, not only by callers."""
    fails(
        "project_not_found",
        world.catalog.ingest,
        uuid7(),
        world.root,
        E(world, "a.tif"),
        "a",
        DIGEST,
        1,
    )
    asset = ready_asset(world)
    # Lineage cannot cross projects, even through the database directly.
    fails(
        "immutable",
        world.catalog.publish,
        world.other,
        [ArtifactItem("out.tif", "image/tiff", DIGEST)],
        [LineageParent("asset", asset["id"], "derived_from")],
    )
    with (
        pytest.raises(psycopg.errors.ForeignKeyViolation),
        psycopg.connect(world.dsn) as connection,
    ):
        connection.execute(
            "INSERT INTO workspace.assets (id,project_id,root_id,source_entry_id,display_name,"
            "sha256,state,retention,revision,created_at,updated_at) "
            "VALUES (%s,%s,%s,'YQ','x',%s,'ingesting','project',1,now(),now())",
            (uuid7(), uuid7(), world.root, DIGEST),
        )


def test_req_dbschema_004(world):
    """Optimistic concurrency: one writer per revision, stale writes refused."""
    asset = world.catalog.ingest(world.project, world.root, E(world, "a.tif"), "a.tif", DIGEST, 10)

    def settle(target):
        try:
            return world.catalog.settle_asset(asset["id"], 1, target)["state"]
        except CatalogError as error:
            return error.code

    with ThreadPoolExecutor(6) as pool:
        outcomes = list(pool.map(settle, ["ready", "rejected"] * 3))
    assert sum(outcome in {"ready", "rejected"} for outcome in outcomes) == 1
    assert set(outcomes) - {"ready", "rejected"} <= {"transition_not_allowed"}
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(world.dsn) as connection:
        connection.execute(
            "UPDATE workspace.assets SET revision=revision+5 WHERE id=%s", (asset["id"],)
        )
    fails("transition_not_allowed", world.catalog.settle_asset, asset["id"], 2, "rejected")


def test_req_dbschema_006(world):
    """Artifacts use logical IDs and relative locators only."""
    assert object_locator(DIGEST) == f"objects/{DIGEST[:2]}/{DIGEST[2:4]}/{DIGEST}"
    for name in ("/etc/passwd", "../x.tif", "a/../../x", "a\\b"):
        fails("invalid_entry", ArtifactItem, name, "image/tiff", DIGEST)
    ready_asset(world)
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(world.dsn) as connection:
        set_id = uuid7()
        connection.execute(
            "INSERT INTO workspace.artifact_sets VALUES "
            "(%s,%s,'staging',NULL,'project',1,now(),now(),NULL)",
            (set_id, world.project),
        )
        connection.execute(
            "INSERT INTO workspace.artifact_items VALUES (%s,%s,'../x','image/tiff',%s)",
            (set_id, world.project, DIGEST),
        )


def test_req_dbschema_009(world, monkeypatch):
    """Events are written in the same transaction as the change; rollback drops both."""
    asset = world.catalog.ingest(world.project, world.root, E(world, "a.tif"), "a.tif", DIGEST, 10)
    assert world.sql("SELECT kind FROM workspace.outbox WHERE aggregate_id=%s", (asset["id"],)) == [
        ("AssetIngesting",)
    ]
    original = PostgresCatalogStore.insert

    def failing(self, table, record):
        if table == "outbox":
            raise CatalogError("authority_unavailable")
        return original(self, table, record)

    monkeypatch.setattr(PostgresCatalogStore, "insert", failing)
    fails(
        "authority_unavailable",
        world.catalog.ingest,
        world.project,
        world.root,
        E(world, "b.tif"),
        "b",
        OTHER,
        10,
    )
    assert world.sql("SELECT count(*) FROM workspace.assets WHERE sha256=%s", (OTHER,)) == [(0,)]


def test_req_artlayout_002(world):
    """Objects are content-addressed, shared by identical content and immutable."""
    world.catalog.ingest(world.project, world.root, E(world, "a.tif"), "a.tif", DIGEST, 10)
    world.catalog.ingest(world.other, world.root, E(world, "b.tif"), "b.tif", DIGEST, 10)
    assert world.sql("SELECT count(*), min(locator) FROM workspace.objects") == [
        (1, object_locator(DIGEST))
    ]
    fails(
        "hash_mismatch",
        world.catalog.ingest,
        world.project,
        world.root,
        E(world, "c.tif"),
        "c",
        DIGEST,
        11,
    )
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(world.dsn) as connection:
        connection.execute("UPDATE workspace.objects SET size_bytes=1")


def test_artifact_lineage_consistency(world):
    """artifact_lineage_consistency: parents exist, are settled and share the project."""
    asset = ready_asset(world)
    item = [ArtifactItem("out.tif", "image/tiff", DIGEST)]
    first = world.catalog.publish(
        world.project, item, [LineageParent("asset", asset["id"], "input")]
    )
    second = world.catalog.publish(
        world.project, item, [LineageParent("artifact_set", first["id"], "refines")]
    )
    edges = world.sql(
        "SELECT child_set_id, parent_kind, parent_id FROM workspace.lineage_edges "
        "ORDER BY child_set_id"
    )
    assert edges == [
        (first["id"], "asset", asset["id"]),
        (second["id"], "artifact_set", first["id"]),
    ]
    pending = world.catalog.ingest(world.project, world.root, E(world, "b.tif"), "b.tif", OTHER, 10)
    fails(
        "immutable",
        world.catalog.publish,
        world.project,
        item,
        [LineageParent("asset", pending["id"], "input")],
    )
    fails(
        "immutable",
        world.catalog.publish,
        world.project,
        item,
        [LineageParent("artifact_set", uuid7(), "input")],
    )
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(world.dsn) as connection:
        connection.execute("DELETE FROM workspace.lineage_edges")


def test_atomic_artifactset_publication_failure_recovery(world):
    """All-or-nothing publication, immutability after publish and stale staging recovery."""
    ready_asset(world)
    items = [
        ArtifactItem("a.tif", "image/tiff", DIGEST),
        ArtifactItem("b/meta.json", "application/json", DIGEST),
    ]

    def crash():
        raise CatalogError("authority_unavailable")

    fails(
        "authority_unavailable",
        world.catalog.publish,
        world.project,
        items,
        [],
        fail_after_items=crash,
    )
    assert world.sql("SELECT count(*) FROM workspace.artifact_sets") == [(0,)]
    assert world.sql("SELECT count(*) FROM workspace.artifact_items") == [(0,)]
    published = world.catalog.publish(world.project, items, [])
    assert published["state"] == "published" and len(published["manifest_sha256"]) == 64
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(world.dsn) as connection:
        connection.execute(
            "INSERT INTO workspace.artifact_items VALUES (%s,%s,'c.tif','image/tiff',%s)",
            (published["id"], world.project, DIGEST),
        )
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(world.dsn) as connection:
        connection.execute("UPDATE workspace.artifact_sets SET state='failed', revision=revision+1")
    # A staging set left behind by an interrupted multi-step flow is recovered as failed.
    stale = uuid7()
    world.sql(
        "INSERT INTO workspace.artifact_sets VALUES (%s,%s,'staging',NULL,'project',1,"
        "now()-interval '2 hours',now()-interval '2 hours',NULL)",
        (stale, world.project),
    )
    assert world.catalog.recover(timedelta(hours=1)) == [stale]
    assert world.sql("SELECT state FROM workspace.artifact_sets WHERE id=%s", (stale,)) == [
        ("failed",)
    ]
    assert world.catalog.recover(timedelta(hours=1)) == []


def test_catalog_190k_metadata_pagination_search(world):
    """190k catalogued assets: keyset pages and prefix search stay index-driven."""
    world.sql(
        "INSERT INTO workspace.objects (sha256, size_bytes, created_at) VALUES (%s, 10, now())",
        (DIGEST,),
    )
    world.sql(
        """INSERT INTO workspace.assets (id,project_id,root_id,source_entry_id,display_name,sha256,
           state,retention,revision,created_at,updated_at)
           SELECT gen_random_uuid(), %s, %s, 'e' || g, 'cena_' || lpad(g::text, 6, '0') || '.tif',
                  %s, 'ready', 'project', 1, now() + g * interval '1 microsecond', now()
           FROM generate_series(1, 190000) AS g""",
        (world.project, world.root, DIGEST),
    )
    world.sql("ANALYZE workspace.assets")
    started = time.perf_counter()
    page = world.catalog.search(world.project, None, None, 200)
    cursor, pages = (page[-1]["created_at"], page[-1]["id"]), 1
    while pages < 25:
        page = world.catalog.search(world.project, None, cursor, 200)
        cursor, pages = (page[-1]["created_at"], page[-1]["id"]), pages + 1
    assert page[-1]["display_name"] == "cena_005000.tif"
    found = world.catalog.search(world.project, "cena_18999", None, 50)
    assert [row["display_name"] for row in found][:2] == ["cena_189990.tif", "cena_189991.tif"]
    assert time.perf_counter() - started < 10
    for plan_query, values in (
        (
            "SELECT * FROM workspace.assets WHERE project_id=%s AND (created_at,id) > (now(),%s) "
            "ORDER BY created_at, id LIMIT 200",
            (world.project, uuid7()),
        ),
        (
            "SELECT * FROM workspace.assets WHERE project_id=%s "
            "AND lower(display_name) COLLATE \"C\" LIKE 'cena\\_18%%' "
            'ORDER BY lower(display_name) COLLATE "C", id LIMIT 50',
            (world.project,),
        ),
    ):
        plan = "\n".join(row[0] for row in world.sql("EXPLAIN " + plan_query, values))
        assert "Index" in plan and "Seq Scan" not in plan, plan


def test_directory_picker_path_traversal_symlink_escape(world, tmp_path):
    """Only registered roots are reachable: no traversal, absolute path or symlink escape."""
    root = tmp_path / "acervo"
    (root / "lote").mkdir(parents=True)
    (root / "lote" / "cena.tif").write_bytes(b"x" * 5)
    outside = tmp_path / "fora"
    outside.mkdir()
    (outside / "segredo.txt").write_text("nao")
    os.symlink(outside, root / "atalho")
    os.symlink(outside / "segredo.txt", root / "lote" / "link.txt")
    os.mkfifo(root / "fila")
    rid, base = world.root, str(root)

    listing = {entry.name: entry for entry in filesystem.children(rid, base, None)}
    assert set(listing) == {"lote"}
    nested = filesystem.children(rid, base, listing["lote"].entry_id)
    assert [(e.name, e.kind, e.size_bytes) for e in nested] == [("cena.tif", "file", 5)]
    assert decode_entry(nested[0].entry_id) == (rid, decode_entry(nested[0].entry_id)[1])
    assert decode_entry(nested[0].entry_id)[1].as_posix() == "lote/cena.tif"
    assert nested[0].parent_id == listing["lote"].entry_id

    for raw in (
        "../fora/segredo.txt",
        "/etc/passwd",
        "lote/../../fora",
        "lote//cena.tif",
        "lote\\cena.tif",
        "lote/./cena.tif",
    ):
        fails("invalid_entry", encode_entry, rid, raw)
    forged = base64.urlsafe_b64encode(rid.bytes + b"../fora/segredo.txt").decode().rstrip("=")
    for bad in (forged, "!!", "", "YQ==", "short"):
        fails("invalid_entry", filesystem.entry, rid, base, bad)
    # An id minted for another root is not honoured under this one.
    fails("entry_not_found", filesystem.entry, rid, base, encode_entry(uuid7(), "lote"))
    for through_link in ("atalho", "atalho/segredo.txt", "lote/link.txt", "fila"):
        fails("entry_not_found", filesystem.entry, rid, base, encode_entry(rid, through_link))
    fails("root_not_found", filesystem.children, rid, str(tmp_path / "inexistente"), None)
