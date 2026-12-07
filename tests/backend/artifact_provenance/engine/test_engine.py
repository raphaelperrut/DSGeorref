"""STORY-0064: consistent backup and verified restore of database plus workspace objects."""

import json
import uuid
from datetime import timedelta
from pathlib import Path

from dsgeorref.contexts.artifact_provenance.adapters.backup.engine import (
    BackupEngine,
    EngineSettings,
    locator,
)
from dsgeorref.contexts.artifact_provenance.adapters.backup.verifier import RestoreVerifier

ACTOR = uuid.uuid4()


def backup(b, classes=None):
    queued = b.registry.request(ACTOR, classes, "teste")
    return b.engine.run(queued["id"])


def validate(b, backup_id, verifier=None):
    check = b.registry.validation(ACTOR, backup_id, "isolated")
    return (verifier or b.verifier).validate(check["id"])


def test_epic_013_armazenamento_roundtrip(backups):
    b = backups
    done = backup(b)
    assert done["state"] == "complete", done.get("failure_reason")
    folder = b.engine.path(done["id"])
    manifest = json.loads((folder / "manifest.json").read_bytes())
    assert manifest == done["manifest"]
    assert manifest["objects"]["count"] == 3
    assert set(manifest["schema_heads"]) == {
        "identity",
        "workspace",
        "provenance",
        "jobs",
        "planning",
    }
    for digest in b.digests:
        assert (folder / locator(digest)).read_bytes() == (b.objects / locator(digest)).read_bytes()
    assert not list(b.engine.settings.backup_root.glob(".partial-*"))
    # A real restore into a scratch database passes and unlocks the readiness gate.
    result = validate(b, done["id"])
    assert (result["state"], result["findings"]) == ("passed", []), result
    assert b.registry.restore_demonstrated() is True
    assert b.sql("SELECT count(*) FROM pg_database WHERE datname LIKE 'restore_check_%%'") == [(0,)]
    # Objects written after the snapshot are not part of this backup.
    only_db = backup(b, ["database"])
    assert (
        only_db["manifest"]["objects"] == {}
        and not (b.engine.path(only_db["id"]) / "objects").exists()
    )


def test_epic_013_armazenamento_recovery(backups):
    b = backups
    # 1. Engine failure (a catalogued object vanished): backup fails, nothing published.
    (b.objects / locator(b.digests[0])).unlink()
    failed = backup(b)
    assert failed["state"] == "failed" and failed["failure_reason"].startswith("engine:")
    assert not b.engine.path(failed["id"]).exists()
    assert not list(b.engine.settings.backup_root.glob(".partial-*"))
    (b.objects / locator(b.digests[0])).parent.mkdir(parents=True, exist_ok=True)
    (b.objects / locator(b.digests[0])).write_bytes(b"cena 0" * 100)

    # 2. Interrupted run: stale running set and its partial directory are recovered.
    stuck = b.registry.request(ACTOR)
    b.registry.start(stuck["id"])
    (b.engine.settings.backup_root / f".partial-{stuck['id']}").mkdir()
    report = b.engine.recover(timedelta(0))
    assert report == {
        "failed": [str(stuck["id"])],
        "published": [],
        "removed_partial": [f".partial-{stuck['id']}"],
    }

    # 3. Tampering and loss are findings, never a silent pass.
    done = backup(b)
    folder = b.engine.path(done["id"])
    victim = folder / locator(b.digests[1])
    original = victim.read_bytes()
    victim.write_bytes(b"adulterado")
    assert validate(b, done["id"])["findings"] == ["object_digest_mismatch"]
    victim.write_bytes(original)
    dump = folder / "database.dump"
    saved = dump.read_bytes()
    dump.write_bytes(saved[:-10])
    assert validate(b, done["id"])["findings"] == ["database_digest_mismatch"]
    dump.write_bytes(saved)
    victim.unlink()
    assert validate(b, done["id"])["findings"] == ["object_missing"]
    victim.write_bytes(original)
    (folder / "manifest.json").write_text("{}")
    assert validate(b, done["id"])["findings"] == ["manifest_digest_mismatch"]
    (folder / "manifest.json").write_bytes(
        json.dumps(done["manifest"], sort_keys=True, separators=(",", ":")).encode()
    )
    unknown = RestoreVerifier(
        b.engine, heads=lambda: {"identity": set(), "workspace": set(), "provenance": set()}
    )
    assert validate(b, done["id"], unknown)["findings"] == ["schema_head_unknown"]
    assert validate(b, done["id"])["state"] == "passed"
    assert validate(b, failed["id"])["findings"] == ["backup_not_complete"]

    # 4. A broken restore toolchain fails closed.
    broken = BackupEngine(
        b.registry,
        EngineSettings(b.dsn, b.engine.settings.backup_root, b.objects, Path("/nonexistent-bin")),
    )
    assert validate(b, done["id"], RestoreVerifier(broken))["findings"] == ["restore_failed"]
