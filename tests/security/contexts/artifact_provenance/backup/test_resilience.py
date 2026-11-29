"""STORY-0066 / #142: resilience of backup and restore under concurrency, crashes and timeouts."""

import contextlib
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from conftest import put_object
from dsgeorref.contexts.artifact_provenance.adapters.backup.engine import (
    BackupEngine,
    EngineSettings,
    locator,
)
from dsgeorref.contexts.artifact_provenance.adapters.backup.verifier import RestoreVerifier
from dsgeorref.contexts.artifact_provenance.domain.backup.model import RetentionPolicy

ACTOR = uuid.uuid4()


def run(b, engine=None):
    queued = b.registry.request(ACTOR, None, "resiliencia")
    return (engine or b.engine).run(queued["id"])


def validate(b, backup_id, verifier=None):
    check = b.registry.validation(ACTOR, backup_id)
    return (verifier or b.verifier).validate(check["id"])


def test_epic_013_resiliencia(backups, monkeypatch, tmp_path):
    b = backups
    # 1. Writes during the backup do not leak into it: the snapshot is the boundary.
    original_dump = BackupEngine._dump
    late = {}

    def write_during_dump(self, snapshot, output):
        late["digest"] = put_object(b.dsn, b.objects, b"chegou depois do snapshot")
        return original_dump(self, snapshot, output)

    monkeypatch.setattr(BackupEngine, "_dump", write_during_dump)
    done = run(b)
    monkeypatch.setattr(BackupEngine, "_dump", original_dump)
    assert done["state"] == "complete"
    assert done["manifest"]["objects"]["count"] == 3
    assert not (b.engine.path(done["id"]) / locator(late["digest"])).exists()
    assert validate(b, done["id"])["state"] == "passed"

    # 2. Concurrent validations of the same backup do not interfere (isolated scratch DBs).
    with ThreadPoolExecutor(3) as pool:
        states = list(pool.map(lambda _: validate(b, done["id"])["state"], range(3)))
    assert states == ["passed"] * 3
    assert b.sql("SELECT count(*) FROM pg_database WHERE datname LIKE 'restore_check_%%'") == [(0,)]

    # 3. A crash after the catalogue says complete but before the folder is published.
    original_replace = os.replace
    crashed = {}

    def crash(source, target):
        if Path(source).name.startswith(".partial-"):
            crashed["id"] = Path(source).name[len(".partial-") :]
            raise SystemExit("processo morto")
        return original_replace(source, target)

    monkeypatch.setattr(os, "replace", crash)
    with contextlib.suppress(SystemExit):
        run(b)
    monkeypatch.setattr(os, "replace", original_replace)
    stuck = uuid.UUID(crashed["id"])
    assert b.sql("SELECT state FROM provenance.backup_sets WHERE id=%s", (stuck,)) == [
        ("complete",)
    ]
    report = b.engine.recover(timedelta(hours=1))
    assert report["published"] == [str(stuck)]
    assert validate(b, stuck)["state"] == "passed"

    # 4. A hung pg_dump is bounded by the timeout and fails closed.
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "pg_dump").write_text("#!/bin/sh\nsleep 30\n")
    (fake_bin / "pg_dump").chmod(0o755)
    slow = BackupEngine(
        b.registry,
        EngineSettings(b.dsn, b.engine.settings.backup_root, b.objects, fake_bin, timeout=1),
    )
    hung = run(b, slow)
    assert hung["state"] == "failed" and "TimeoutExpired" in hung["failure_reason"]
    assert not list(b.engine.settings.backup_root.glob(".partial-*"))

    # 5. Retention removes the files of deleted backups, never the proven one.
    b.registry.set_policy(ACTOR, RetentionPolicy(keep_last=1, max_age_days=None))
    newest = run(b)
    deleted = b.registry.apply_retention(ACTOR)
    purged = b.engine.purge_deleted()
    assert set(purged) == {str(item) for item in deleted}
    assert all(not b.engine.path(item).exists() for item in deleted)
    assert b.engine.path(newest["id"]).exists()
    assert validate(b, deleted[0])["findings"] == ["backup_deleted"]
    assert b.engine.purge_deleted() == []


def test_backup_fails_closed_without_publishing(backups, tmp_path):
    b = backups
    # The working directory cannot be created: the backup fails and nothing is complete.
    queued = b.registry.request(ACTOR)
    (b.engine.settings.backup_root / f".partial-{queued['id']}").write_text("ocupado")
    failed = b.engine.run(queued["id"])
    assert failed["state"] == "failed"
    assert b.registry.restore_demonstrated() is False
    # A verifier with no PostgreSQL reachable fails the validation instead of passing it.
    done = run(b)
    offline = BackupEngine(
        b.registry,
        EngineSettings(
            "postgresql://nobody@127.0.0.1:1/none",
            b.engine.settings.backup_root,
            b.objects,
            b.engine.settings.pg_bin,
        ),
    )
    assert validate(b, done["id"], RestoreVerifier(offline))["findings"] == ["restore_failed"]
