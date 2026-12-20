"""The capabilities of each stage (EPIC-029 Lote 1, REQ-AI-008, REQ-AI-010, ADR-051).

A capability is one way of doing one stage: a bootstrap from the photo index, a probable
search, the classical matcher, the Strong Geometric Verifier. Each one is a versioned
contract declaring, before anything runs, its stage, kind, inputs, preconditions (the
evidence that must already exist), outputs, the profile it needs, its budget and, in
words, when it is eligible. Bootstrap, search and AI are capabilities inside stages, never
modes of their own (REQ-UX-002).

Invariants, checked against the stage catalog:
- the stage exists and allows every output the capability declares;
- a retrieval or bootstrap capability only recovers or ranks reference candidates: it
  never produces GCPs, a homography or an acceptance (REQ-AI-010);
- only a verifier accepts; an AI capability never accepts nor gives a verdict, and runs
  only after a typed classic failure (classic first, ADR-051);
- preconditions are inputs, and every input either comes from outside the stages or is
  produced by an earlier stage.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .fields import IDENT, SEMVER, PlanError, digest, keys, names, prose, text, version
from .stages import EVIDENCE, EXTERNAL, PRODUCED, StageCatalog

CAPABILITY_CATALOG_SCHEMA_VERSION = "1.2.0"  # 1.2.0: the scene search's pins (EPIC-059)
KINDS = ("bootstrap", "retrieval", "classic", "ai", "verifier", "record", "render")
PROFILE_KINDS_2_1 = ("search_profile", "matching_profile", "sgv_profile", "output_profile")
# EPIC-059 Lote 4 (ADR-068 D8): the scene search pins its profile, its request and the
# recipes of the alternative references by SHA-256, as every other profile.
PROFILE_KINDS = (
    *PROFILE_KINDS_2_1,
    "scene_search_profile",
    "scene_search_request",
    "reference_recipes",
)
# EPIC-060 Lote 2 (ADR-069 D6): a plan also pins the acquisition policy by SHA-256. No
# capability asks for it as its profile: it rules what the scene search may download.
PIN_KINDS = (*PROFILE_KINDS, "acquisition_policy")
RASTER = "georeferenced_raster"
SEARCH_ONLY = ("reference_candidates",)
CAPABILITY_KEYS = (
    "capability_id",
    "capability_version",
    "stage",
    "kind",
    "summary",
    "eligible_when",
    "inputs",
    "preconditions",
    "outputs",
    "profile_kind",
    "budget",
)


@dataclass(frozen=True)
class Budget:
    work_units_per_item: int
    network: bool


@dataclass(frozen=True)
class Capability:
    capability_id: str
    capability_version: str
    stage: str
    kind: str
    summary: str
    eligible_when: str
    inputs: tuple[str, ...]
    preconditions: tuple[str, ...]
    outputs: tuple[str, ...]
    profile_kind: str | None
    budget: Budget

    @property
    def ref(self) -> str:
        return f"{self.capability_id}@{self.capability_version}"


@dataclass(frozen=True)
class CapabilityCatalog:
    catalog_version: str
    stage_catalog_version: str
    capabilities: tuple[Capability, ...]
    digest: str

    def capability(self, ref: str) -> Capability | None:
        return next((c for c in self.capabilities if c.ref == ref), None)


def _budget(record: Any, where: str) -> Budget:
    record = keys(record, ("work_units_per_item", "network"), f"{where}: budget")
    units, network = record["work_units_per_item"], record["network"]
    if isinstance(units, bool) or not isinstance(units, int) or units < 1:
        raise PlanError(f"{where}: budget.work_units_per_item deve ser inteiro >= 1")
    if not isinstance(network, bool):
        raise PlanError(f"{where}: budget.network deve ser booleano")
    return Budget(units, network)


def parse_capability(record: Any) -> Capability:
    where = f"capability {record.get('capability_id') if isinstance(record, Mapping) else '?'}"
    record = keys(record, CAPABILITY_KEYS, where)
    kind, profile = record["kind"], record["profile_kind"]
    if kind not in KINDS:
        raise PlanError(f"{where}: kind usa só {', '.join(KINDS)}")
    if profile is not None and profile not in PROFILE_KINDS:
        raise PlanError(f"{where}: profile_kind usa só {', '.join(PROFILE_KINDS)} ou null")
    return Capability(
        capability_id=text(record, "capability_id", where, IDENT),
        capability_version=text(record, "capability_version", where, SEMVER),
        stage=text(record, "stage", where, IDENT),
        kind=kind,
        summary=prose(record, "summary", where),
        eligible_when=prose(record, "eligible_when", where),
        inputs=names(record, "inputs", where, EVIDENCE),
        preconditions=names(record, "preconditions", where, EVIDENCE),
        outputs=names(record, "outputs", where, PRODUCED),
        profile_kind=profile,
        budget=_budget(record["budget"], where),
    )


def _kind_violations(capability: Capability) -> list[str]:
    where, outputs = f"capability {capability.ref}", set(capability.outputs)
    out = []
    if capability.kind in ("retrieval", "bootstrap") and outputs - set(SEARCH_ONLY):
        extra = ", ".join(sorted(outputs - set(SEARCH_ONLY)))
        out.append(
            f"{where}: {capability.kind} só recupera ou ranqueia referências; não gera {extra}"
        )
    if "acceptance" in outputs and capability.kind != "verifier":
        out.append(f"{where}: só um verificador emite aceite")
    if (RASTER in outputs) != (capability.kind == "render"):
        out.append(f"{where}: só um render produz {RASTER}, e todo render o produz")
    if capability.kind == "render" and (
        outputs != {RASTER} or "acceptance" not in capability.preconditions
    ):
        out.append(f"{where}: render só produz {RASTER} e só de uma foto aceita (acceptance)")
    if capability.kind == "ai":
        if outputs & {"acceptance", "sgv_verdict"}:
            out.append(f"{where}: IA nunca emite veredito nem aceite")
        if "classic_failure" not in capability.preconditions:
            out.append(f"{where}: IA só roda depois de uma falha clássica tipada (classic_failure)")
    return out


def capability_violations(capability: Capability, stages: StageCatalog) -> list[str]:
    where = f"capability {capability.ref}"
    stage = stages.stage(capability.stage)
    if stage is None:
        return [f"{where}: etapa desconhecida: {capability.stage}"]
    out = []
    if not capability.outputs:
        out.append(f"{where}: sem saídas")
    out += [
        f"{where}: a etapa {stage.stage_id} não produz {o}"
        for o in capability.outputs
        if o not in stage.allowed_outputs
    ]
    out += [
        f"{where}: pré-condição {p} não é entrada"
        for p in capability.preconditions
        if p not in capability.inputs
    ]
    position = stages.position(stage.stage_id)
    producer = {o: stages.position(s.stage_id) for s in stages.stages for o in s.allowed_outputs}
    out += [
        f"{where}: a entrada {i} não vem de fora nem de uma etapa anterior"
        for i in capability.inputs
        if i not in EXTERNAL and producer.get(i, position) >= position
    ]
    return out + _kind_violations(capability)


def parse_capability_catalog(document: Any, stages: StageCatalog) -> CapabilityCatalog:
    where = "catálogo de capabilities"
    fields = ("schema_version", "catalog_version", "stage_catalog_version", "capabilities")
    record = keys(document, fields, where)
    version(record, CAPABILITY_CATALOG_SCHEMA_VERSION, where)
    items = record["capabilities"]
    if not isinstance(items, list) or not items:
        raise PlanError(f"{where}: ao menos uma capability")
    catalog = CapabilityCatalog(
        catalog_version=text(record, "catalog_version", where, SEMVER),
        stage_catalog_version=text(record, "stage_catalog_version", where, SEMVER),
        capabilities=tuple(parse_capability(c) for c in items),
        digest=digest(record),
    )
    problems = []
    if catalog.stage_catalog_version != stages.catalog_version:
        problems.append(f"{where}: feito para o catálogo de etapas {catalog.stage_catalog_version}")
    seen = Counter(c.ref for c in catalog.capabilities)
    problems += [f"capability repetida: {k}" for k, n in sorted(seen.items()) if n > 1]
    for capability in catalog.capabilities:
        problems += capability_violations(capability, stages)
    if problems:
        raise PlanError("; ".join(problems))
    return catalog
