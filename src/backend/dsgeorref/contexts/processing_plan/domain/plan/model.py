"""The ProcessingPlan 2.x (EPIC-029 Lote 3, REQ-UX-002, ADR-051).

A plan is immutable: the project and the input snapshot it is for, each input image by
SHA-256, the strategy, the catalogs it was planned against (version and SHA-256), the
capabilities it composes (exactly one per stage, in stage order: bootstrap, search and AI
are capabilities, never modes of their own), the profiles pinned by SHA-256, the budget
and the SHA-256 of the eligibility report that justified it. `digest` is the SHA-256 of the
canonical content, without the plan id, state and revision: the same request always plans
the same digest. A plan parses fail-closed and writes back exactly the document it was
read from (lossless round trip). Since 2.4.0 a PlanVariant (EPIC-065, ADR-071) carries
`variant_of`, inside the content digest.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..catalog import PlanError, digest
from ..catalog.capabilities import PIN_KINDS, PROFILE_KINDS, PROFILE_KINDS_2_1
from ..catalog.fields import keys

PLAN_SCHEMA_VERSION = "2.4.0"  # 2.4.0: a PlanVariant says what it varies (EPIC-065, ADR-071)
# Stored 2.1.0 to 2.3.0 plans stay readable: each version only adds (ADR-068 D8: the scene
# search's pins; ADR-069 D6: the acquisition policy; ADR-071 D2: `variant_of`).
READ_VERSIONS = {
    "2.1.0": PROFILE_KINDS_2_1,
    "2.2.0": PROFILE_KINDS,
    "2.3.0": PIN_KINDS,
    PLAN_SCHEMA_VERSION: PIN_KINDS,
}
OPTIONAL = {PLAN_SCHEMA_VERSION: ("variant_of",)}  # an optional key, by version
STRATEGIES = ("classic-first",)
STATES = ("draft", "validated", "superseded")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
HEX64 = re.compile(r"^[a-f0-9]{64}$")
REF = re.compile(r"^[a-z][a-z0-9_-]{1,63}@[0-9]+\.[0-9]+\.[0-9]+$")
PROFILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@:-]{0,127}$")
PLAN_KEYS = (
    "schema_version",
    "id",
    "project_id",
    "input_snapshot_id",
    "inputs",
    "strategy",
    "quality_profile_id",
    "output_profile_id",
    "catalogs",
    "capabilities",
    "profiles",
    "budgets",
    "eligibility_sha256",
    "state",
    "revision",
    "digest",
)
IDENTITY = ("id", "state", "revision", "digest")  # outside the content digest


@dataclass(frozen=True)
class ProcessingPlan:
    document: Mapping[str, Any]  # the canonical document, as written

    @property
    def digest(self) -> str:
        return str(self.document["digest"])

    @property
    def capabilities(self) -> tuple[str, ...]:
        return tuple(self.document["capabilities"])

    @property
    def inputs(self) -> tuple[tuple[str, str], ...]:
        return tuple((i["asset_id"], i["sha256"]) for i in self.document["inputs"])


def content_digest(document: Mapping[str, Any]) -> str:
    return digest({k: v for k, v in document.items() if k not in IDENTITY})


def _match(value: Any, pattern: re.Pattern[str], where: str, name: str) -> None:
    if not isinstance(value, str) or not pattern.match(value):
        raise PlanError(f"{where}: {name} inválido")


def _inputs(value: Any, where: str) -> None:
    if not isinstance(value, list) or not value:
        raise PlanError(f"{where}: ao menos uma imagem de entrada")
    for item in value:
        item = keys(item, ("asset_id", "sha256"), f"{where}: entrada")
        _match(item["asset_id"], UUID, where, "asset_id")
        _match(item["sha256"], HEX64, where, "sha256 da entrada")
    if len({i["asset_id"] for i in value}) != len(value):
        raise PlanError(f"{where}: imagem de entrada repetida")


def _pins(record: Mapping[str, Any], where: str) -> None:
    catalogs = keys(record["catalogs"], ("stage", "capability"), f"{where}: catalogs")
    for pin in catalogs.values():
        pin = keys(pin, ("version", "sha256"), f"{where}: catalogs")
        _match(pin["sha256"], HEX64, where, "sha256 do catálogo")
    profiles, kinds = record["profiles"], READ_VERSIONS[record["schema_version"]]
    if not isinstance(profiles, Mapping) or any(k not in kinds for k in profiles):
        raise PlanError(f"{where}: profiles usa só {', '.join(kinds)}")
    for value in profiles.values():
        _match(value, HEX64, where, "sha256 do perfil")
    budget = keys(record["budgets"], ("work_units_per_item", "network"), f"{where}: budgets")
    units = budget["work_units_per_item"]
    if isinstance(units, bool) or not isinstance(units, int) or units < 1:
        raise PlanError(f"{where}: budgets.work_units_per_item deve ser inteiro >= 1")
    if not isinstance(budget["network"], bool):
        raise PlanError(f"{where}: budgets.network deve ser booleano")


def _fields(record: Mapping[str, Any], where: str) -> None:
    for name in ("id", "project_id", "input_snapshot_id"):
        _match(record[name], UUID, where, name)
    _inputs(record["inputs"], where)
    if record["strategy"] not in STRATEGIES:
        raise PlanError(f"{where}: strategy usa só {', '.join(STRATEGIES)}")
    _match(record["quality_profile_id"], PROFILE_ID, where, "quality_profile_id")
    if record["output_profile_id"] is not None:
        _match(record["output_profile_id"], PROFILE_ID, where, "output_profile_id")
    capabilities = record["capabilities"]
    if not isinstance(capabilities, list) or not capabilities:
        raise PlanError(f"{where}: ao menos uma capability")
    for ref in capabilities:
        _match(ref, REF, where, "capability")
    if len(set(capabilities)) != len(capabilities):
        raise PlanError(f"{where}: capability repetida")
    _pins(record, where)
    _match(record["eligibility_sha256"], HEX64, where, "eligibility_sha256")
    if record["state"] not in STATES:
        raise PlanError(f"{where}: state usa só {', '.join(STATES)}")
    revision = record["revision"]
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise PlanError(f"{where}: revision deve ser inteiro >= 1")


def _variant_of(value: Any, where: str) -> None:
    """ADR-071 D2: the plan it varies and the first plan of the chain, by digest."""
    record = keys(value, ("digest", "root"), f"{where}: variant_of")
    _match(record["digest"], HEX64, where, "variant_of.digest")
    _match(record["root"], HEX64, where, "variant_of.root")


def _record(document: Any, where: str) -> Mapping[str, Any]:
    version = document.get("schema_version") if isinstance(document, Mapping) else None
    if version not in READ_VERSIONS:
        raise PlanError(f"{where}: schema_version deve ser {' ou '.join(READ_VERSIONS)}")
    present = tuple(k for k in OPTIONAL.get(version, ()) if k in document)
    return keys(document, (*PLAN_KEYS, *present), where)


def parse_plan(document: Any) -> ProcessingPlan:
    """Shape only; `plan_violations` checks the plan against the catalogs."""
    where = "ProcessingPlan"
    record = _record(document, where)
    _fields(record, where)
    if "variant_of" in record:
        _variant_of(record["variant_of"], where)
        if record["revision"] < 2:
            raise PlanError(f"{where}: uma variante tem revision >= 2")
    if record["digest"] != content_digest(record):
        raise PlanError(f"{where}: digest não confere com o conteúdo")
    return ProcessingPlan(dict(record))
