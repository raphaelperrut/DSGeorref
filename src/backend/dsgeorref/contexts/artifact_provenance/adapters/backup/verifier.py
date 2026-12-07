"""Restore validation: verify the stored artifacts, then restore into a scratch database.

A validation passes only when the manifest, the dump and every object match their
digests, every schema head is known to the running code (ADR-026) and pg_restore
recreates the schemas with the same heads and object list in an isolated database.
"""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from dsgeorref.contexts.artifact_provenance.domain.backup.model import (
    object_list_digest,
    verify_manifest,
)
from psycopg import sql
from psycopg.conninfo import make_conninfo

from .engine import SCHEMAS, BackupEngine, file_digest, locator

KnownHeads = Callable[[], dict[str, set[str]]]


def known_heads() -> dict[str, set[str]]:
    """Revisions shipped with this code for each schema, from the Alembic scripts."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    contexts = Path(__file__).resolve().parents[3]
    locations = {
        "identity": contexts / "identity_access/adapters/local_identity/migrations",
        "workspace": contexts / "project_workspace/adapters/catalog/migrations",
        "provenance": contexts / "artifact_provenance/adapters/backup/migrations",
        "jobs": contexts / "job_orchestration/adapters/jobs/migrations",
        "planning": contexts / "processing_plan/adapters/api/migrations",
    }
    heads = {}
    for schema, location in locations.items():
        config = Config()
        config.set_main_option("script_location", str(location))
        heads[schema] = {
            script.revision for script in ScriptDirectory.from_config(config).walk_revisions()
        }
    return heads


class RestoreVerifier:
    def __init__(self, engine: BackupEngine, heads: KnownHeads = known_heads) -> None:
        self.engine, self.heads = engine, heads

    def validate(self, validation: UUID) -> dict[str, Any]:
        registry = self.engine.registry
        with registry.uow() as store:
            check = store.get("restore_validations", {"id": validation})
            backup = store.get("backup_sets", {"id": check["backup_set_id"]}) if check else None
        if check is None or backup is None:
            from dsgeorref.contexts.artifact_provenance.domain.backup.model import BackupError

            raise BackupError("backup_not_found")
        registry.settle_validation(validation, "running", [])
        findings = self._findings(backup, validation)
        return registry.settle_validation(validation, "failed" if findings else "passed", findings)

    def _findings(self, backup: dict[str, Any], validation: UUID) -> list[str]:
        if backup["deleted_at"] is not None:
            return ["backup_deleted"]
        if backup["state"] != "complete":
            return ["backup_not_complete"]
        folder, manifest = self.engine.path(backup["id"]), backup["manifest"]
        try:
            stored = json.loads((folder / "manifest.json").read_bytes())
        except (OSError, ValueError):
            stored = None
        if stored != manifest or not verify_manifest(manifest, backup["manifest_sha256"]):
            return ["manifest_digest_mismatch"]
        findings = self._artifacts(folder, manifest)
        known = self.heads()
        if any(
            head not in known.get(schema, set())
            for schema, head in manifest["schema_heads"].items()
        ):
            findings.append("schema_head_unknown")
        if (
            not findings
            and "database" in manifest["classes"]
            and not self._restores(folder, manifest, validation)
        ):
            findings.append("restore_failed")
        return sorted(set(findings))

    def _artifacts(self, folder: Path, manifest: dict[str, Any]) -> list[str]:
        findings = []
        if "database" in manifest["classes"]:
            dump = folder / "database.dump"
            database = manifest["database"]
            if not dump.is_file() or file_digest(dump) != (
                database["sha256"],
                database["size_bytes"],
            ):
                findings.append("database_digest_mismatch")
        if "workspace_objects" in manifest["classes"]:
            present = sorted(p.name for p in (folder / "objects").glob("*/*/*") if p.is_file())
            if object_list_digest(present) != manifest["objects"]["list_sha256"]:
                findings.append("object_missing")
            elif any(file_digest(folder / locator(d))[0] != d for d in present):
                findings.append("object_digest_mismatch")
        return findings

    def _restores(self, folder: Path, manifest: dict[str, Any], validation: UUID) -> bool:
        """pg_restore into a throwaway database and compare heads and object list.

        The scratch database is named after the validation, so concurrent validations
        of the same backup never share or drop each other's database.
        """
        settings = self.engine.settings
        scratch = f"restore_check_{validation.hex}"
        try:
            admin = make_conninfo(settings.dsn, dbname="postgres")
            with psycopg.connect(admin, autocommit=True) as connection:
                connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(scratch)))
        except psycopg.Error:
            return False
        try:
            return self._compare(folder, manifest, scratch)
        except (subprocess.SubprocessError, OSError, psycopg.Error):
            return False
        finally:
            try:
                with psycopg.connect(admin, autocommit=True) as connection:
                    connection.execute(
                        sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                            sql.Identifier(scratch)
                        )
                    )
            except psycopg.Error:
                pass

    def _compare(self, folder: Path, manifest: dict[str, Any], scratch: str) -> bool:
        settings = self.engine.settings
        args, env = settings.environment()
        # fixed PostgreSQL tool argv, no shell
        subprocess.run(  # nosec B603
            [
                settings.tool("pg_restore"),
                *args,
                f"--dbname={scratch}",
                "--no-owner",
                "--exit-on-error",
                str(folder / "database.dump"),
            ],
            env=env,
            check=True,
            capture_output=True,
            timeout=settings.timeout,
        )
        with psycopg.connect(make_conninfo(settings.dsn, dbname=scratch)) as connection:
            heads = {
                schema: _value(
                    connection.execute(
                        # closed SCHEMAS
                        f"SELECT version_num FROM {schema}.alembic_version"  # nosec B608
                    )
                )
                # A backup taken before a schema was covered is compared on its own list.
                for schema in SCHEMAS
                if schema in manifest["schema_heads"]
            }
            objects = [
                row[0]
                for row in connection.execute("SELECT sha256 FROM workspace.objects").fetchall()
            ]
        same_objects = "workspace_objects" not in manifest["classes"] or (
            object_list_digest(objects) == manifest["objects"]["list_sha256"]
        )
        return heads == manifest["schema_heads"] and same_objects


def _value(cursor: Any) -> Any:
    """The single value of a one-row query; an empty result is a failure, never None[0]."""
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError("the query returned no row")
    return row[0]
