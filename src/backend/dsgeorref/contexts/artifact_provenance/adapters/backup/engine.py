"""Consistent backup and verified restore for PostgreSQL plus workspace objects (STORY-0064).

Backup: one REPEATABLE READ transaction exports a snapshot; pg_dump runs on that
snapshot while the same transaction lists schema heads and object hashes. Objects
are immutable and content-addressed, so each is copied and re-hashed. Work happens in
a `.partial-<id>` directory renamed into place only after the manifest is recorded.
"""

import hashlib
import os
import shutil
import subprocess
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from dsgeorref.contexts.artifact_provenance.application.backup.registry import BackupRegistry
from dsgeorref.contexts.artifact_provenance.domain.backup.model import (
    BackupError,
    Manifest,
    canonical,
    object_list_digest,
)
from psycopg.conninfo import conninfo_to_dict

SCHEMAS = ("identity", "workspace", "provenance", "jobs", "planning")
CHUNK = 1 << 20
PRIVATE = 0o700


def locator(digest: str) -> str:
    return f"objects/{digest[:2]}/{digest[2:4]}/{digest}"


def file_digest(path: Path) -> tuple[str, int]:
    computed, size = hashlib.sha256(), 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            computed.update(chunk)
            size += len(chunk)
    return computed.hexdigest(), size


@dataclass(frozen=True)
class EngineSettings:
    dsn: str
    backup_root: Path
    objects_root: Path
    pg_bin: Path | None = None
    timeout: float = 600.0

    def tool(self, name: str) -> str:
        return str(self.pg_bin / name) if self.pg_bin else name

    def environment(self) -> tuple[list[str], dict[str, str]]:
        """Connection arguments without the password, which goes through PGPASSWORD."""
        info = conninfo_to_dict(self.dsn)
        env = {**os.environ}
        if info.get("password"):
            env["PGPASSWORD"] = str(info["password"])
        args = [
            f"--host={info.get('host', '127.0.0.1')}",
            f"--port={info.get('port', 5432)}",
            f"--username={info.get('user', '')}",
        ]
        return args, env


class BackupEngine:
    def __init__(self, registry: BackupRegistry, settings: EngineSettings) -> None:
        self.registry, self.settings = registry, settings
        root = settings.backup_root
        # Backups hold password and token hashes: owner-only, never through a symlink.
        root.mkdir(mode=PRIVATE, parents=True, exist_ok=True)
        if root.is_symlink() or not root.is_dir() or root.stat().st_uid != os.geteuid():
            raise BackupError("authority_unavailable")
        root.chmod(PRIVATE)

    def path(self, backup: UUID) -> Path:
        return self.settings.backup_root / str(backup)

    def run(self, backup: UUID) -> dict[str, Any]:
        row = self.registry.start(backup)
        partial = self.settings.backup_root / f".partial-{backup}"
        try:
            shutil.rmtree(partial, ignore_errors=True)
            partial.mkdir(mode=PRIVATE)
            manifest = self._capture(backup, tuple(row["classes"]), partial)
            (partial / "manifest.json").write_bytes(canonical(manifest.document()))
            done = self.registry.complete(backup, manifest)
            os.replace(partial, self.path(backup))
            return done
        except (OSError, subprocess.SubprocessError, psycopg.Error, BackupError) as error:
            shutil.rmtree(partial, ignore_errors=True)
            reason = getattr(error, "code", None) or type(error).__name__
            return self.registry.fail(backup, f"engine:{reason}")

    def _capture(self, backup: UUID, classes: tuple[str, ...], target: Path) -> Manifest:
        with psycopg.connect(self.settings.dsn, autocommit=False) as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            snapshot = _value(connection.execute("SELECT pg_export_snapshot()"))
            watermark = _value(connection.execute("SELECT now()"))
            heads = {
                schema: _value(
                    connection.execute(
                        # closed SCHEMAS
                        f"SELECT version_num FROM {schema}.alembic_version"  # nosec B608
                    )
                )
                for schema in SCHEMAS
            }
            database: dict[str, Any] = {}
            if "database" in classes:
                database = self._dump(snapshot, target / "database.dump")
            objects: dict[str, Any] = {}
            if "workspace_objects" in classes:
                rows = connection.execute(
                    "SELECT sha256, size_bytes FROM workspace.objects ORDER BY sha256"
                ).fetchall()
                objects = self._copy_objects(rows, target)
            connection.rollback()
        return Manifest(backup, watermark, classes, database, objects, heads)

    def _dump(self, snapshot: str, output: Path) -> dict[str, Any]:
        args, env = self.settings.environment()
        info = conninfo_to_dict(self.settings.dsn)
        command = [
            self.settings.tool("pg_dump"),
            *args,
            f"--dbname={info['dbname']}",
            f"--snapshot={snapshot}",
            "--format=custom",
            "--no-owner",
            *[f"--schema={schema}" for schema in SCHEMAS],
            f"--file={output}",
        ]
        # fixed PostgreSQL tool argv, no shell
        subprocess.run(  # nosec B603
            command, env=env, check=True, capture_output=True, timeout=self.settings.timeout
        )
        digest, size = file_digest(output)
        return {"format": "pg_dump_custom", "sha256": digest, "size_bytes": size}

    def _copy_objects(self, rows: list[tuple[str, int]], target: Path) -> dict[str, Any]:
        for digest, size in rows:
            source = self.settings.objects_root / locator(digest)
            destination = target / locator(digest)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            if file_digest(destination) != (digest, size):
                raise BackupError("authority_unavailable")
        return {"count": len(rows), "list_sha256": object_list_digest([d for d, _ in rows])}

    def recover(self, older_than: timedelta) -> dict[str, list[str]]:
        """Settle interrupted runs: publish a recorded backup, discard the rest."""
        failed = [str(item) for item in self.registry.recover(older_than)]
        removed, published = [], []
        for partial in self.settings.backup_root.glob(".partial-*"):
            row = self._row(partial.name[len(".partial-") :])
            if row is not None and row["state"] == "running":
                continue
            if (
                row is not None
                and row["state"] == "complete"
                and row["deleted_at"] is None
                and not self.path(row["id"]).exists()
            ):
                # The catalogue committed before the crash: finish the publication.
                os.replace(partial, self.path(row["id"]))
                published.append(str(row["id"]))
                continue
            shutil.rmtree(partial, ignore_errors=True)
            removed.append(partial.name)
        return {
            "failed": failed,
            "published": sorted(published),
            "removed_partial": sorted(removed),
        }

    def purge_deleted(self) -> list[str]:
        """Remove the files of backups that retention soft-deleted (the rows stay audited)."""
        purged = []
        for folder in self.settings.backup_root.iterdir():
            if folder.name.startswith("."):
                continue
            row = self._row(folder.name)
            if row is not None and row["deleted_at"] is not None:
                shutil.rmtree(folder)
                purged.append(folder.name)
        return sorted(purged)

    def _row(self, name: str) -> dict[str, Any] | None:
        try:
            identifier = UUID(name)
        except ValueError:
            return None
        with self.registry.uow() as store:
            return store.get("backup_sets", {"id": identifier})


def _value(cursor: Any) -> Any:
    """The single value of a one-row query; an empty result is a failure, never None[0]."""
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError("the query returned no row")
    return row[0]
