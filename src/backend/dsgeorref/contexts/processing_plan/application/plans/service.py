"""API-004 use cases of the BC-004 ProcessingPlan (EPIC-029 Lote 4, REQ-UX-002).

Every call is authorized by BC-002 against the project of the plan. A plan is created
once per idempotency key (the same key and body replay the first plan; a different body
conflicts), planned by the domain from the request, the instance's planning profile and
the official catalogs, and stored immutable. A request the planner cannot plan (a stage
without an eligible capability) is a `conflict` with the reasons. The preview estimates
the work of a stored plan; the capability list is the catalog's availability on this
instance; `snapshot` is the ExecutionPlanSnapshot the job orchestrator runs (BC-010).
"""

import hashlib
import json
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from typing import Any, Protocol
from uuid import UUID

from ...domain.catalog import CapabilityCatalog, PlanError, StageCatalog
from ...domain.catalog.capabilities import PROFILE_KINDS
from ...domain.plan import Blocked, ProcessingPlan, build_plan, execution_snapshot, parse_plan
from ...domain.planner import CONTEXT_SCHEMA_VERSION, eligibility, parse_context
from .errors import ApiError
from .requests import asset_ids, idempotency_key, plan_request, profile_pins

CREATE = "post_projects_projectid_processing_plans"
# Looks the given assets of a project up in BC-003: id -> SHA-256 of the ready ones.
AssetLookup = Callable[[UUID, list[UUID]], dict[UUID, str]]


class Store(Protocol):
    def now(self) -> Any: ...
    def new_id(self) -> UUID: ...
    def get(self, table: str, key: dict[str, Any]) -> dict[str, Any] | None: ...
    def insert(self, table: str, record: dict[str, Any]) -> None: ...


UnitOfWork = Callable[[], AbstractContextManager[Store]]


class Authorizer(Protocol):
    def authenticate(self, credential: Any) -> UUID: ...
    def authorize(
        self, credential: Any, operation: str, project: UUID | None, *, mutation: bool
    ) -> UUID: ...


def _hash(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


class Plans:
    def __init__(
        self,
        uow: UnitOfWork,
        access: Authorizer,
        catalogs: tuple[StageCatalog, CapabilityCatalog],
        profile: Mapping[str, Any],
        assets: AssetLookup,
    ) -> None:
        self.uow, self.access, self.catalogs = uow, access, catalogs
        self.profile, self.assets = profile, assets

    def create(
        self, credential: Any, key: Any, project: UUID, body: Mapping[str, Any]
    ) -> ProcessingPlan:
        key = idempotency_key(key)
        ids, pins = asset_ids(body.get("assetIds")), profile_pins(body.get("profileIds"))
        if body.get("providerPolicy") is not None:
            raise ApiError(
                "validation_failed", "providerPolicy: aquisição automática é do EPIC-060"
            )
        actor = self.access.authorize(credential, "processing_plan:create", project, mutation=True)
        found = self.assets(project, ids)
        if any(i not in found for i in ids):
            raise ApiError("not_found", "assetIds")
        inputs = [{"asset_id": str(i), "sha256": found[i]} for i in ids]
        payload = {"project": str(project), "assets": sorted(map(str, ids)), "pins": pins}
        try:
            return self._create(actor, key, project, inputs, pins, payload)
        except ApiError as error:
            if error.code != "conflict" or error.detail is not None:
                raise
            return self._create(actor, key, project, inputs, pins, payload)  # a concurrent twin won

    def _create(
        self,
        actor: UUID,
        key: str,
        project: UUID,
        inputs: list[dict[str, str]],
        pins: dict[str, str],
        payload: dict[str, Any],
    ) -> ProcessingPlan:
        identity = {"operation": CREATE, "principal_id": actor, "key_hash": _hash(key)}
        with self.uow() as store:
            earlier = store.get("requests", identity)
            if earlier is not None:
                if earlier["payload_hash"] != _hash(payload):
                    raise ApiError("conflict", "Idempotency-Key usada com outro pedido")
                row = store.get("processing_plans", {"id": earlier["outcome_id"]})
                if row is None:
                    raise ApiError("internal_error")
                return parse_plan(row["document"])
            plan_id, now = store.new_id(), store.now()
            request = plan_request(plan_id, project, inputs, pins, self.profile)
            try:
                document = build_plan(request, *self.catalogs)
            except Blocked as error:
                raise ApiError("conflict", str(error)) from error
            except PlanError as error:
                raise ApiError("validation_failed", str(error)) from error
            store.insert(
                "processing_plans",
                {
                    "id": plan_id,
                    "project_id": project,
                    "digest": document["digest"],
                    "document": document,
                    "created_by": actor,
                    "created_at": now,
                },
            )
            outcome = {"payload_hash": _hash(payload), "outcome_id": plan_id, "created_at": now}
            store.insert("requests", {**identity, **outcome})
        return parse_plan(document)

    def _stored(self, plan_id: UUID) -> dict[str, Any] | None:
        with self.uow() as store:
            return store.get("processing_plans", {"id": plan_id})

    def get(
        self, credential: Any, plan_id: UUID, action: str = "processing_plan:read"
    ) -> ProcessingPlan:
        row = self._stored(plan_id)
        if row is None:
            self.access.authenticate(credential)  # who asks is known before "not found"
            raise ApiError("not_found")
        mutation = action != "processing_plan:read"
        self.access.authorize(credential, action, row["project_id"], mutation=mutation)
        return parse_plan(row["document"])

    def preview(
        self, credential: Any, key: Any, plan_id: UUID, body: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Pure estimate of a stored plan: no state changes, so a repeated key is harmless."""
        idempotency_key(key)
        hardware, provider = body.get("hardwareProfile"), body.get("includeProviderSearch", False)
        if (hardware is not None and not isinstance(hardware, str)) or not isinstance(
            provider, bool
        ):
            raise ApiError("validation_failed", "hardwareProfile ou includeProviderSearch")
        plan = self.get(credential, plan_id, "processing_plan:preview")
        capabilities = [self.catalogs[1].capability(ref) for ref in plan.capabilities]
        units = sum(c.budget.work_units_per_item for c in capabilities if c is not None)
        warnings = []
        if provider:
            warnings.append("provider_search_unavailable: aquisição de referências é do EPIC-060")
        if hardware is not None:
            warnings.append("hardware_profile_ignored: o plano não depende do hardware")
        return {
            "planId": str(plan_id),
            "estimatedWorkUnits": units * len(plan.inputs),
            "warnings": warnings,
            "eligibleCapabilities": list(plan.capabilities),
        }

    def capabilities(self, credential: Any) -> list[dict[str, Any]]:
        """Availability on this instance: the planning profile, every profile kind pinned."""
        self.access.authorize(credential, "capability:list", None, mutation=False)
        stages, catalog = self.catalogs
        pinned = dict.fromkeys(PROFILE_KINDS, "0" * 64)
        context = {
            "schema_version": CONTEXT_SCHEMA_VERSION,
            "stages": list(self.profile["stages"]),
            "evidence": list(self.profile["evidence"]),
            "profiles": pinned,
            "budget": dict(self.profile["budget"]),
        }
        report = eligibility(stages, catalog, parse_context(context, stages))
        return [
            {
                "capabilityId": row["capability"],
                "available": row["eligible"],
                "reasonCode": row["reasons"][0]["code"] if row["reasons"] else None,
                "profileVersions": [],
            }
            for row in report["decisions"]
        ]

    def snapshot(self, project: UUID, plan_id: UUID) -> dict[str, Any] | None:
        """BC-010 plan authority: the plan's ExecutionPlanSnapshot, None if not this project's."""
        row = self._stored(plan_id)
        if row is None or row["project_id"] != project:
            return None
        return execution_snapshot(parse_plan(row["document"]), *self.catalogs)
