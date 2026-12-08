"""The canonical stages of a ProcessingPlan (EPIC-029 Lote 1, REQ-AI-008, ADR-051).

A stage is a step of the classic-first pipeline, owned by one bounded context, run on one
job resource class, after the stages it requires. Each stage declares the evidence it is
allowed to produce, and each kind of evidence comes from exactly one stage: a candidate
GCP or homography can only come from `matching`, an acceptance only from `verification`.
The vocabulary of evidence is closed; some of it comes from outside every stage (the
target image, the reference raster, the approximate location, the sheet prior and a
typed classic failure).
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .fields import IDENT, OWNER, SEMVER, PlanError, digest, keys, names, text, version

STAGE_CATALOG_SCHEMA_VERSION = "1.1.0"  # 1.1.0: georeferenced_raster (EPIC-044)
EXTERNAL = (
    "target_image",
    "reference_raster",
    "approximate_location",
    "sheet_prior",
    "classic_failure",
)
PRODUCED = (
    "reference_candidates",
    "gcp",
    "homography",
    "sgv_verdict",
    "acceptance",
    "provenance_manifest",
    "georeferenced_raster",
)
EVIDENCE = EXTERNAL + PRODUCED
# The resource classes of the job envelope (BC-010 published language).
RESOURCE_CLASSES = ("interactive", "standard", "batch", "gpu")
STAGE_KEYS = ("stage_id", "owner", "resource_class", "requires", "allowed_outputs")


@dataclass(frozen=True)
class Stage:
    stage_id: str
    owner: str
    resource_class: str
    requires: tuple[str, ...]
    allowed_outputs: tuple[str, ...]


@dataclass(frozen=True)
class StageCatalog:
    catalog_version: str
    stages: tuple[Stage, ...]
    digest: str

    def stage(self, stage_id: str) -> Stage | None:
        return next((s for s in self.stages if s.stage_id == stage_id), None)

    def position(self, stage_id: str) -> int:
        return next(i for i, s in enumerate(self.stages) if s.stage_id == stage_id)


def _stage(record: Any) -> Stage:
    where = f"etapa {record.get('stage_id') if isinstance(record, Mapping) else '?'}"
    record = keys(record, STAGE_KEYS, where)
    resource = record["resource_class"]
    if resource not in RESOURCE_CLASSES:
        raise PlanError(f"{where}: resource_class usa só {', '.join(RESOURCE_CLASSES)}")
    requires = record["requires"]
    if not isinstance(requires, list) or any(not isinstance(r, str) for r in requires):
        raise PlanError(f"{where}: requires deve ser uma lista de etapas")
    return Stage(
        stage_id=text(record, "stage_id", where, IDENT),
        owner=text(record, "owner", where, OWNER),
        resource_class=resource,
        requires=tuple(requires),
        allowed_outputs=names(record, "allowed_outputs", where, PRODUCED),
    )


def stage_violations(catalog: StageCatalog) -> list[str]:
    out = []
    seen = Counter(s.stage_id for s in catalog.stages)
    out += [f"etapa repetida: {k}" for k, n in sorted(seen.items()) if n > 1]
    earlier: set[str] = set()
    for stage in catalog.stages:
        out += [
            f"etapa {stage.stage_id}: requer {r}, que não vem antes dela"
            for r in stage.requires
            if r not in earlier
        ]
        if not stage.allowed_outputs:
            out.append(f"etapa {stage.stage_id}: sem saídas permitidas")
        earlier.add(stage.stage_id)
    producers = Counter(o for s in catalog.stages for o in s.allowed_outputs)
    out += [
        f"evidência produzida por mais de uma etapa: {o}" for o, n in producers.items() if n > 1
    ]
    return out


def parse_stage_catalog(document: Any) -> StageCatalog:
    where = "catálogo de etapas"
    record = keys(document, ("schema_version", "catalog_version", "stages"), where)
    version(record, STAGE_CATALOG_SCHEMA_VERSION, where)
    stages = record["stages"]
    if not isinstance(stages, list) or not stages:
        raise PlanError(f"{where}: ao menos uma etapa")
    catalog = StageCatalog(
        catalog_version=text(record, "catalog_version", where, SEMVER),
        stages=tuple(_stage(s) for s in stages),
        digest=digest(record),
    )
    if problems := stage_violations(catalog):
        raise PlanError("; ".join(problems))
    return catalog
