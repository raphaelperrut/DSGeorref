"""Compose BC-013 backup/restore on BC-002 transactions, PostgreSQL and the filesystem."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from dsgeorref.contexts.artifact_provenance.application.backup.registry import BackupRegistry
from dsgeorref.contexts.artifact_provenance.application.backup.service import (
    BackupService,
    Submit,
    deferred,
    queued_only,
)
from dsgeorref.contexts.artifact_provenance.domain.backup.model import BackupError
from dsgeorref.contexts.identity_access.application.local_identity.transactions import (
    IdentityTransactions,
)
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from psycopg.conninfo import conninfo_to_dict

from .engine import BackupEngine, EngineSettings
from .identity import ProvenanceAccess, ProvenanceAuthorizer
from .postgres import SqlBackupUnitOfWork
from .verifier import RestoreVerifier

POLICY = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/artifact_provenance/dat"
    / "backup-restore-consistente-entre-banco-e-arquivos/access.json"
)
SUPPORTED = "1.0.0"


@dataclass(frozen=True)
class ProvenanceRuntime:
    tx: IdentityTransactions
    service: BackupService
    engine: BackupEngine


def build_provenance(
    tx: IdentityTransactions,
    dsn: str,
    backup_root: str,
    objects_root: str,
    pg_bin: str | None = None,
    policy_path: Path = POLICY,
    submit: Submit | None = None,
) -> ProvenanceRuntime:
    """Fail closed on an unknown policy, relative directories or an implicit database.

    With `submit` (the EPIC-015 maintenance publisher) requests only queue the work.
    """
    try:
        document = json.loads(policy_path.read_text(encoding="utf-8"))
        if (
            document["version"] != SUPPORTED
            or document["administrator_project_bypass"] is not False
        ):
            raise ValueError("unsupported provenance access policy")
        governed = IdentityTransactions(
            ProvenanceAccess(tx.access, document),
            tx.passwords,
            tx.web,
            tx.eligibility,
            tx._replay_key,
        )
        engine = _engine(dsn, backup_root, objects_root, pg_bin)
        verifier = RestoreVerifier(engine)
        run, validate = (
            deferred(engine.registry, submit) if submit else (engine.run, verifier.validate)
        )
        service = BackupService(engine.registry, ProvenanceAuthorizer(governed), run, validate)
        return ProvenanceRuntime(governed, service, engine)
    except (BackupError, OSError, ValueError, TypeError, KeyError) as error:
        raise Denied("internal_error") from error


def _engine(dsn: str, backup_root: str, objects_root: str, pg_bin: str | None) -> BackupEngine:
    if not Path(backup_root).is_absolute() or not Path(objects_root).is_absolute():
        raise ValueError("backup and object directories must be absolute")
    if not conninfo_to_dict(dsn).get("dbname"):
        raise ValueError("database must be explicit")
    registry = BackupRegistry(SqlBackupUnitOfWork(dsn))
    settings = EngineSettings(
        dsn, Path(backup_root), Path(objects_root), Path(pg_bin) if pg_bin else None
    )
    return BackupEngine(registry, settings)


def build_maintenance(
    dsn: str, backup_root: str, objects_root: str, pg_bin: str | None = None
) -> dict[str, Callable[[UUID], str]]:
    """Handlers for the EPIC-015 maintenance tasks, run by the worker process."""
    try:
        engine = _engine(dsn, backup_root, objects_root, pg_bin)
    except (BackupError, OSError, ValueError) as error:
        raise Denied("internal_error") from error
    return {
        "backup": queued_only(engine.registry, "backup_sets", engine.run),
        "restore_validation": queued_only(
            engine.registry, "restore_validations", RestoreVerifier(engine).validate
        ),
    }
