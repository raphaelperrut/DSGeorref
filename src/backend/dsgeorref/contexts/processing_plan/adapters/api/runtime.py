"""Compose the BC-004 API-004 surface on BC-002 transactions and PostgreSQL (EPIC-029).

The official catalogs and the instance's planning profile are read once, fail-closed; the
input images are looked up in BC-003 through the `assets` port (AssetRef).
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from dsgeorref.contexts.identity_access.application.local_identity.transactions import (
    IdentityTransactions,
)
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied

from ...application.plans.service import AssetLookup, Plans
from ...domain.catalog import PlanError
from ...domain.catalog.fields import keys, names, version
from ...domain.catalog.stages import EXTERNAL
from ..catalog.loading import load_catalogs
from .identity import PlanningAccess, PlanningAuthorizer
from .postgres import PlanningUnitOfWork

ROOT = Path(__file__).resolve().parents[7]
CATALOG = ROOT / "infra/processing-plan"
ACCESS = ROOT / "contracts/contexts/processing_plan/geo/api-de-planos/access.json"
ACCESS_SUPPORTED = "1.0.0"


@dataclass(frozen=True)
class PlanningRuntime:
    tx: IdentityTransactions
    plans: Plans


def load_profile(path: Path, stage_ids: tuple[str, ...]) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    where = "perfil de planejamento"
    fields = ("schema_version", "profile_id", "profile_version", "stages", "evidence", "budget")
    record = dict(keys(document, fields, where))
    version(record, "1.0.0", where)
    if not names(record, "stages", where, stage_ids):
        raise PlanError(f"{where}: ao menos uma etapa")
    names(record, "evidence", where, EXTERNAL)
    keys(record["budget"], ("work_units_per_item", "network"), f"{where}: budget")
    return record


def build_planning(
    tx: IdentityTransactions,
    dsn: str,
    assets: AssetLookup,
    catalog: Path = CATALOG,
    access_path: Path = ACCESS,
) -> PlanningRuntime:
    """Fail closed on an unknown policy, catalog or profile."""
    try:
        access = json.loads(access_path.read_text(encoding="utf-8"))
        if (
            access["version"] != ACCESS_SUPPORTED
            or access["administrator_project_bypass"] is not False
            or not access["project_role_grants"]
        ):
            raise ValueError("unsupported planning access policy")
        stages, capabilities = load_catalogs(catalog)
        stage_ids = tuple(s.stage_id for s in stages.stages)
        profile = load_profile(catalog / "planning-profile.json", stage_ids)
        governed = IdentityTransactions(
            PlanningAccess(tx.access, access), tx.passwords, tx.web, tx.eligibility, tx._replay_key
        )
        plans = Plans(
            PlanningUnitOfWork(dsn),
            PlanningAuthorizer(governed),
            (stages, capabilities),
            profile,
            assets,
        )
        return PlanningRuntime(governed, plans)
    except (OSError, ValueError, TypeError, KeyError) as error:  # PlanError is a ValueError
        raise Denied("internal_error") from error


def build_planning_on_workspace(
    tx: IdentityTransactions, dsn: str, workspace: Any
) -> PlanningRuntime:
    """The composition's entry: the input images are the ready BC-003 assets of the plan's
    project, read through the workspace runtime's unit of work (AssetRef)."""

    def assets(project: UUID, ids: list[UUID]) -> dict[UUID, str]:
        with workspace.uow() as store:
            rows = [store.get("assets", {"id": asset}) for asset in ids]
        return {
            row["id"]: row["sha256"]
            for row in rows
            if row is not None and row["project_id"] == project and row["state"] == "ready"
        }

    return build_planning(tx, dsn, assets)
