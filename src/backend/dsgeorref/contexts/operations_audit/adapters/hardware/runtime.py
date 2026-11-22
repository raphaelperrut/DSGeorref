"""Compose the hardware preflight; an untrusted profiles document fails closed."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from dsgeorref.contexts.identity_access.application.local_identity.transactions import (
    IdentityTransactions,
)
from dsgeorref.contexts.operations_audit.application.hardware.preflight import Preflight
from dsgeorref.contexts.operations_audit.domain.hardware.model import Catalog
from psycopg.conninfo import conninfo_to_dict

from .identity import HardwareAuthorizer
from .postgres import PostgresSnapshotStore
from .probe import HostProbe

PROFILES = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/operations_audit/plt"
    / "preflight-de-hardware-e-executionprofiles-cpu-gpu-hibr/execution-profiles.json"
)


def load_catalog(path: Path = PROFILES) -> Catalog:
    return Catalog.load(json.loads(path.read_text(encoding="utf-8")))


def build_preflight(
    dsn: str,
    directories: Mapping[str, str],
    profiles_path: Path = PROFILES,
    gpu_command: Sequence[str] = ("nvidia-smi",),
) -> Preflight:
    if not conninfo_to_dict(dsn).get("dbname"):
        raise ValueError("database must be explicit")
    if not all(Path(directory).is_absolute() for directory in directories.values()):
        raise ValueError("directories must be absolute")
    probe = HostProbe(directories, gpu_command)
    return Preflight(probe, load_catalog(profiles_path), PostgresSnapshotStore(dsn))


@dataclass(frozen=True)
class HardwareRuntime:
    preflight: Preflight
    authorizer: HardwareAuthorizer


def build_hardware(
    tx: IdentityTransactions, dsn: str, directories: Mapping[str, str]
) -> HardwareRuntime:
    """GET /admin/resources over the same database and directories as the instance."""
    return HardwareRuntime(build_preflight(dsn, directories), HardwareAuthorizer(tx))


def directories_from(environ: Mapping[str, str]) -> dict[str, str]:
    """Labelled directories whose free space the profiles may require."""
    labels = {
        "workspace_objects": "DSGEOREF_WORKSPACE_OBJECTS_DIR",
        "backups": "DSGEOREF_BACKUP_DIR",
    }
    return {label: environ[name] for label, name in labels.items() if environ.get(name)}
