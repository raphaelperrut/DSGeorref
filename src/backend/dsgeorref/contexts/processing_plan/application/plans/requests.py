"""The API-004 bodies and views, and the planning profile (EPIC-029 Lote 4).

The frozen POST /projects/{projectId}/processing-plans carries only `assetIds`,
`profileIds` and `providerPolicy`. The rest of the planning context comes from the
instance's planning profile (a design choice of this lot, under D6): the stages every
plan wants, the evidence the instance guarantees for each image and the budget per image. Each
profile id is `kind:sha256` (search_profile, matching_profile or sgv_profile).
`providerPolicy` must be null: automatic acquisition is EPIC-060.
"""

import re
import uuid
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from ...domain.catalog.capabilities import PROFILE_KINDS
from ...domain.plan import REQUEST_SCHEMA_VERSION, ProcessingPlan
from ...domain.planner import CONTEXT_SCHEMA_VERSION
from .errors import ApiError

PROFILE = re.compile(r"^(search_profile|matching_profile|sgv_profile):([a-f0-9]{64})$")
MAX_ASSETS = 1000
MIN_KEY, MAX_KEY = 16, 128
# input_snapshot_id: a name-based UUID of the project and the sorted input digests.
SNAPSHOTS = uuid.UUID("0193b1a0-6c1e-7a00-8000-000000000285")


def idempotency_key(key: Any) -> str:
    if not isinstance(key, str) or not MIN_KEY <= len(key) <= MAX_KEY or not key.strip():
        raise ApiError("validation_failed", "Idempotency-Key")
    return key


def asset_ids(value: Any) -> list[UUID]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_ASSETS:
        raise ApiError("validation_failed", "assetIds")
    try:
        ids = [UUID(v) for v in value if isinstance(v, str)]
    except ValueError as error:
        raise ApiError("validation_failed", "assetIds") from error
    if len(ids) != len(value) or len(set(ids)) != len(ids):
        raise ApiError("validation_failed", "assetIds")
    return ids


def profile_pins(value: Any) -> dict[str, str]:
    """`kind:sha256` entries, one per kind."""
    if value is None:
        return {}
    if not isinstance(value, list) or len(value) > len(PROFILE_KINDS):
        raise ApiError("validation_failed", "profileIds")
    matches = [PROFILE.match(v) if isinstance(v, str) else None for v in value]
    if any(m is None for m in matches):
        raise ApiError("validation_failed", "profileIds: tipo:sha256")
    pins = {m[1]: m[2] for m in matches if m is not None}
    if len(pins) != len(value):
        raise ApiError("validation_failed", "profileIds: um por tipo")
    return dict(sorted(pins.items()))


def plan_request(
    plan_id: UUID,
    project: UUID,
    inputs: list[dict[str, str]],
    pins: Mapping[str, str],
    profile: Mapping[str, Any],
) -> dict[str, Any]:
    """The plan-request document of the domain, from the body and the planning profile."""
    digests = ",".join(sorted(i["sha256"] for i in inputs))
    sgv = pins.get("sgv_profile")
    return {
        "schema_version": REQUEST_SCHEMA_VERSION,
        "plan_id": str(plan_id),
        "project_id": str(project),
        "input_snapshot_id": str(uuid.uuid5(SNAPSHOTS, f"{project}|{digests}")),
        "inputs": inputs,
        "quality_profile_id": f"sgv_profile:{sgv}" if sgv else "sgv_profile:nenhum",
        "output_profile_id": None,
        "choices": {},
        "context": {
            "schema_version": CONTEXT_SCHEMA_VERSION,
            "stages": list(profile["stages"]),
            "evidence": list(profile["evidence"]),
            "profiles": dict(pins),
            "budget": dict(profile["budget"]),
        },
    }


def plan_view(plan: ProcessingPlan) -> dict[str, Any]:
    """The API-004 ProcessingPlan resource."""
    document = plan.document
    return {
        "planId": document["id"],
        "projectId": document["project_id"],
        "assetIds": [asset for asset, _sha in plan.inputs],
        "profileIds": [f"{k}:{v}" for k, v in sorted(document["profiles"].items())],
        "version": plan.digest,
        "state": document["state"],
        "revision": document["revision"],
    }
