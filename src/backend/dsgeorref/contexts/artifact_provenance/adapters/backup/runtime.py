"""Compose BC-013 backup/restore on BC-002 transactions, PostgreSQL and the filesystem."""

import json
from dataclasses import dataclass
from pathlib import Path

from dsgeorref.contexts.artifact_provenance.application.backup.registry import BackupRegistry
from dsgeorref.contexts.artifact_provenance.application.backup.service import BackupService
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
) -> ProvenanceRuntime:
    """Fail closed on an unknown policy, relative directories or an implicit database."""
    try:
        document = json.loads(policy_path.read_text(encoding="utf-8"))
        if (
            document["version"] != SUPPORTED
            or document["administrator_project_bypass"] is not False
        ):
            raise ValueError("unsupported provenance access policy")
        if not Path(backup_root).is_absolute() or not Path(objects_root).is_absolute():
            raise ValueError("backup and object directories must be absolute")
        info = conninfo_to_dict(dsn)
        if not info.get("dbname"):
            raise ValueError("database must be explicit")
        governed = IdentityTransactions(
            ProvenanceAccess(tx.access, document),
            tx.passwords,
            tx.web,
            tx.eligibility,
            tx._replay_key,
        )
        registry = BackupRegistry(SqlBackupUnitOfWork(dsn))
        settings = EngineSettings(
            dsn, Path(backup_root), Path(objects_root), Path(pg_bin) if pg_bin else None
        )
        engine = BackupEngine(registry, settings)
        verifier = RestoreVerifier(engine)
        service = BackupService(
            registry, ProvenanceAuthorizer(governed), engine.run, verifier.validate
        )
        return ProvenanceRuntime(governed, service, engine)
    except (BackupError, OSError, ValueError, TypeError, KeyError) as error:
        raise Denied("internal_error") from error
