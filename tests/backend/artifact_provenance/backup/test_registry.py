"""STORY-0063: BC-013 backup persistence, retention and the restore-demonstrated gate."""

import hashlib
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from dsgeorref.contexts.artifact_provenance.adapters.backup.migration import migrate
from dsgeorref.contexts.artifact_provenance.adapters.backup.postgres import uuid7
from dsgeorref.contexts.artifact_provenance.domain.backup.model import (
    BackupError,
    Manifest,
    RetentionPolicy,
    object_list_digest,
    verify_manifest,
)
from sqlalchemy import create_engine, text

ACTOR = uuid7()
DIGEST = hashlib.sha256(b"dump").hexdigest()


def fails(code, call, *args, **kwargs):
    with pytest.raises(BackupError) as error:
        call(*args, **kwargs)
    assert error.value.code == code, error.value.code


def manifest(backup_id, objects=("a" * 64, "b" * 64)):
    return Manifest(
        backup_id,
        datetime.now(UTC),
        ("database", "workspace_objects"),
        {"format": "pg_dump_custom", "sha256": DIGEST, "size_bytes": 4},
        {"count": len(objects), "list_sha256": object_list_digest(list(objects))},
        {
            "identity": "identity_project_visibility_v6",
            "workspace": "workspace_deleted_v4",
            "provenance": "provenance_backup_v1",
        },
    )


def completed(registry):
    backup = registry.request(ACTOR, None, "noturno")
    registry.start(backup["id"])
    return registry.complete(backup["id"], manifest(backup["id"]))


def test_epic_013_persistencia_roundtrip(registry, sql, provenance_urls):
    done = completed(registry)
    assert done["state"] == "complete" and done["revision"] == 3
    stored = sql("SELECT manifest, manifest_sha256, classes FROM provenance.backup_sets")
    document, digest, classes = stored[0]
    assert verify_manifest(document, digest) and classes == ["database", "workspace_objects"]
    assert not verify_manifest({**document, "watermark": "2000-01-01T00:00:00+00:00"}, digest)
    events = [row[0] for row in sql("SELECT kind FROM provenance.outbox ORDER BY created_at")]
    assert events == ["BackupQueued", "BackupRunning", "BackupComplete"]
    fails("invalid_input", registry.request, ACTOR, ["database", "secrets"])
    fails("invalid_input", registry.request, ACTOR, [])
    fails("transition_not_allowed", registry.start, done["id"])
    fails("invalid_input", registry.complete, done["id"], manifest(uuid7()))
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(provenance_urls[0]) as c:
        c.execute("UPDATE provenance.backup_sets SET state='running', revision=revision+1")


def test_epic_013_persistencia_recovery(registry, sql):
    """Crashed engines leave queued/running sets; recovery fails them with an event."""
    stuck = registry.request(ACTOR)
    registry.start(stuck["id"])
    waiting = registry.request(ACTOR)
    sql("UPDATE provenance.outbox SET published_at=now()")
    assert registry.recover(timedelta(hours=1)) == []
    assert sorted(registry.recover(timedelta(0))) == sorted([stuck["id"], waiting["id"]])
    states = sql("SELECT state, failure_reason FROM provenance.backup_sets")
    assert set(states) == {("failed", "interrupted")}
    assert sql("SELECT count(*) FROM provenance.outbox WHERE kind='BackupFailed'") == [(2,)]
    assert registry.recover(timedelta(0)) == []
    fails("backup_not_found", registry.start, uuid7())


def test_req_epic_039(registry):
    """Backup and restore must be demonstrated before real use (readiness gate)."""
    assert registry.restore_demonstrated() is False
    done = completed(registry)
    failed = registry.validation(ACTOR, done["id"], "isolated")
    registry.settle_validation(failed["id"], "failed", ["object_missing"])
    assert registry.restore_demonstrated() is False
    passed = registry.validation(ACTOR, done["id"], "isolated")
    registry.settle_validation(passed["id"], "running", [])
    registry.settle_validation(passed["id"], "passed", [])
    assert registry.restore_demonstrated() is True
    fails("invalid_input", registry.settle_validation, passed["id"], "failed", ["invented"])
    fails("invalid_input", registry.settle_validation, failed["id"], "passed", ["object_missing"])
    fails(
        "transition_not_allowed",
        registry.settle_validation,
        passed["id"],
        "failed",
        ["restore_failed"],
    )
    fails("backup_not_found", registry.validation, ACTOR, uuid7())


def test_retention_deletion_restore(registry, sql, provenance_urls):
    """retention_deletion_restore: audited soft delete that keeps the last proven backup."""
    proven = completed(registry)
    validation = registry.validation(ACTOR, proven["id"])
    registry.settle_validation(validation["id"], "passed", [])
    newer = [completed(registry) for _ in range(3)]
    registry.set_policy(ACTOR, RetentionPolicy(keep_last=2, max_age_days=None))
    deleted = registry.apply_retention(ACTOR)
    # Keep the two newest plus the newest backup proven restorable.
    assert deleted == [newer[0]["id"]]
    events = sql(
        "SELECT backup_set_id, action, reason, policy_revision, actor_id "
        "FROM provenance.retention_events"
    )
    assert events == [(newer[0]["id"], "deleted", "retention_policy", 1, ACTOR)]
    assert registry.restore_demonstrated() is True
    assert registry.apply_retention(ACTOR) == []
    # A deleted backup is immutable, and validations are refused by state.
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(provenance_urls[0]) as c:
        c.execute(
            "UPDATE provenance.backup_sets SET deleted_at=NULL, revision=revision+1 WHERE id=%s",
            (newer[0]["id"],),
        )
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(provenance_urls[0]) as c:
        c.execute("DELETE FROM provenance.retention_events")
    registry.set_policy(ACTOR, RetentionPolicy(keep_last=1, max_age_days=1))
    assert set(registry.apply_retention(None)) == {newer[1]["id"]}
    fails("invalid_input", RetentionPolicy, 0, None)
    fails("invalid_input", RetentionPolicy, 1, 0)
    policy = RetentionPolicy(keep_last=1, max_age_days=1)
    now = datetime.now(UTC)
    rows = [(uuid7(), now - timedelta(days=3)), (uuid7(), now - timedelta(days=2))]
    assert policy.expired(rows, None, now) == [rows[0][0]]


def test_sqlalchemy_alembic_postgis(provenance_urls):
    """Persistence uses SQLAlchemy 2 and Alembic and allows explicit PostGIS SQL."""
    url = provenance_urls[1]
    migrate(url, "upgrade")
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            head = connection.execute(text("SELECT version_num FROM provenance.alembic_version"))
            assert head.scalar_one() == "provenance_backup_v1"
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
            point = connection.execute(
                text(
                    "SELECT ST_AsText(ST_Transform("
                    "ST_SetSRID(ST_MakePoint(:x, :y), 4326), 31983)), "
                    "ST_SRID(ST_SetSRID(ST_MakePoint(:x, :y), 4326))"
                ),
                {"x": -47.93, "y": -15.78},
            ).one()
            assert point[0].startswith("POINT(") and point[1] == 4326
    finally:
        engine.dispose()
