"""Compose the BC-003 workspace services on BC-002 transactions and PostgreSQL."""

import json
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from dsgeorref.contexts.identity_access.application.local_identity.ports import Store
from dsgeorref.contexts.identity_access.application.local_identity.transactions import (
    IdentityTransactions,
)
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.project_workspace.application.catalog.assets import Workspace
from dsgeorref.contexts.project_workspace.application.catalog.projects import Projects

from . import filesystem
from .identity import IdentityAuthorizer, WorkspaceAccess
from .objects import DEFAULT_MAX_BYTES, FileObjectStore
from .postgres import PostgresCatalogUnitOfWork
from .scanner import CommandScanner

POLICY = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/project_workspace/dat"
    / "raizes-de-workspace-api-de-navegacao-segura-catalogo-h/access.json"
)
SUPPORTED = "1.0.0"


@dataclass(frozen=True)
class WorkspaceRuntime:
    tx: IdentityTransactions
    projects: Projects
    workspace: Workspace
    uow: PostgresCatalogUnitOfWork

    def project_exists(self, _store: Store, project: UUID) -> bool:
        """Project authority for BC-002 (replaces the unavailable development port)."""
        with self.uow() as store:
            return store.get("projects", {"id": project}) is not None


def build_workspace(
    tx: IdentityTransactions,
    dsn: str,
    objects_dir: str,
    policy_path: Path = POLICY,
    *,
    scanner_command: str | None = None,
    max_asset_bytes: int | str = DEFAULT_MAX_BYTES,
) -> WorkspaceRuntime:
    """Fail closed on an unknown policy, a relative object directory or missing settings.

    Without `scanner_command` browsing works but asset registration is refused.
    """
    try:
        document = json.loads(policy_path.read_text(encoding="utf-8"))
        if (
            document["version"] != SUPPORTED
            or document["administrator_project_bypass"] is not False
        ):
            raise ValueError("unsupported workspace access policy")
        access = WorkspaceAccess(tx.access, document)
        governed = IdentityTransactions(
            access, tx.passwords, tx.web, tx.eligibility, tx._replay_key
        )
        authorizer = IdentityAuthorizer(governed)
        uow = PostgresCatalogUnitOfWork(dsn)
        objects = FileObjectStore(
            objects_dir, int(max_asset_bytes), CommandScanner.parse(scanner_command)
        )
        workspace = Workspace(uow, authorizer, objects, filesystem.source, filesystem.children)
        return WorkspaceRuntime(governed, Projects(uow, authorizer), workspace, uow)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise Denied("internal_error") from error
