"""Provenance of an artifact set (BC-013, EPIC-026 Lote 1, REQ-ART-001, REQ-AI-005).

A provenance document says how an artifact set came to be: which items (name, media type,
SHA-256), from which inputs (role, SHA-256 and origin: a project asset, another artifact
set or an external source), by which activity (operation, the runner manifest, the job and
attempt when there is one), under which policies (profiles and plan, by SHA-256) and with
which outcome (and the SGV verdict when it judged the result). It is immutable and named
by the SHA-256 of its canonical JSON. Inspired by W3C PROV, without full PROV-JSON.
Every rule here is local to one document; the lineage across documents is Lote 2.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .fields import HEX64, IDENT, MEDIA, NAME, ProvenanceError, choice, keys, listed, text
from .runner import Runner, parse_runner

SCHEMA_VERSION = "1.0.0"
TOP = ("schema_version", "artifact_set", "inputs", "activity", "policies", "outcome")
RETENTIONS = ("project", "pinned")  # the catalog's retention classes (EPIC-012)
ORIGINS = ("asset", "artifact_set", "external")
STATUSES = ("succeeded", "failed")
VERDICTS = ("accepted", "reviewable", "rejected")


@dataclass(frozen=True)
class Item:
    name: str
    media_type: str
    sha256: str


@dataclass(frozen=True)
class Input:
    role: str
    name: str
    sha256: str
    origin: tuple[str, str]  # kind, id


@dataclass(frozen=True)
class Policy:
    kind: str
    id: str
    version: str
    sha256: str


@dataclass(frozen=True)
class Provenance:
    artifact_set_id: str
    project: str
    retention: str
    items: tuple[Item, ...]
    inputs: tuple[Input, ...]
    operation: str
    started_at: datetime
    ended_at: datetime
    runner: Runner
    job: tuple[str, str] | None
    policies: tuple[Policy, ...]
    status: str
    verdict: tuple[str, str | None, str] | None  # verdict, failure class, evidence sha256
    sha256: str


def digest(document: Any) -> str:
    """SHA-256 of the canonical JSON: sorted keys, no spaces, UTF-8."""
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _items(record: Mapping[str, Any], where: str) -> tuple[Item, ...]:
    items = []
    for raw in listed(record, "items", where, minimum=1):
        item = keys(raw, ("name", "media_type", "sha256"), f"{where}.items")
        items.append(
            Item(
                text(item, "name", where, NAME),
                text(item, "media_type", where, MEDIA),
                text(item, "sha256", where, HEX64),
            )
        )
    if len({i.name for i in items}) != len(items):
        raise ProvenanceError(f"{where}: nomes de itens repetidos")
    return tuple(items)


def _inputs(document: Mapping[str, Any]) -> tuple[Input, ...]:
    w = "proveniência.inputs"
    inputs = []
    for raw in listed(document, "inputs", w, minimum=1):
        item = keys(raw, ("role", "name", "sha256", "origin"), w)
        origin = keys(item["origin"], ("kind", "id"), f"{w}.origin")
        if not isinstance(item["name"], str) or not 0 < len(item["name"]) <= 255:
            raise ProvenanceError(f"{w}: name ausente ou longo demais")
        inputs.append(
            Input(
                text(item, "role", w, IDENT),
                item["name"],
                text(item, "sha256", w, HEX64),
                (choice(origin, "kind", ORIGINS, f"{w}.origin"), text(origin, "id", w)),
            )
        )
    return tuple(inputs)


def _moment(record: Mapping[str, Any], key: str, where: str) -> datetime:
    value = text(record, key, where)
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as error:
        raise ProvenanceError(f"{where}: {key} não é uma data-hora ISO 8601") from error
    if moment.tzinfo is None:
        raise ProvenanceError(f"{where}: {key} precisa de fuso horário")
    return moment


def _policies(document: Mapping[str, Any]) -> tuple[Policy, ...]:
    w = "proveniência.policies"
    policies = []
    for raw in listed(document, "policies", w):
        p = keys(raw, ("kind", "id", "version", "sha256"), w)
        policies.append(
            Policy(
                text(p, "kind", w, IDENT),
                text(p, "id", w, IDENT),
                text(p, "version", w),
                text(p, "sha256", w, HEX64),
            )
        )
    if len({p.kind for p in policies}) != len(policies):
        raise ProvenanceError(f"{w}: uma política de cada tipo")
    return tuple(policies)


def _outcome(document: Mapping[str, Any]) -> tuple[str, tuple[str, str | None, str] | None]:
    w = "proveniência.outcome"
    outcome = keys(document["outcome"], ("status", "verdict"), w)
    status = choice(outcome, "status", STATUSES, w)
    if outcome["verdict"] is None:
        return status, None
    v = keys(outcome["verdict"], ("verdict", "failure_class", "evidence_sha256"), f"{w}.verdict")
    failure = v["failure_class"]
    if failure is not None and (not isinstance(failure, str) or not failure):
        raise ProvenanceError(f"{w}.verdict: failure_class deve ser texto ou null")
    verdict = choice(v, "verdict", VERDICTS, f"{w}.verdict")
    if (verdict == "rejected") != (failure is not None):
        raise ProvenanceError(f"{w}.verdict: failure_class existe só (e sempre) num rejeitado")
    return status, (verdict, failure, text(v, "evidence_sha256", w, HEX64))


def _job(activity: Mapping[str, Any], where: str) -> tuple[str, str] | None:
    if activity["job"] is None:
        return None
    job = keys(activity["job"], ("job_id", "attempt_id"), f"{where}.job")
    return text(job, "job_id", where, IDENT), text(job, "attempt_id", where, IDENT)


def parse_provenance(document: Any) -> Provenance:
    w = "proveniência"
    top = keys(document, TOP, w)
    if top["schema_version"] != SCHEMA_VERSION:
        raise ProvenanceError(f"{w}: schema_version deve ser {SCHEMA_VERSION}")
    artifact_set = keys(
        top["artifact_set"], ("id", "project", "retention", "items"), f"{w}.artifact_set"
    )
    activity = keys(
        top["activity"], ("operation", "started_at", "ended_at", "runner", "job"), f"{w}.activity"
    )
    started, ended = _moment(activity, "started_at", w), _moment(activity, "ended_at", w)
    if ended < started:
        raise ProvenanceError(f"{w}.activity: termina antes de começar")
    items, inputs = _items(artifact_set, f"{w}.artifact_set"), _inputs(top)
    if {i.sha256 for i in items} & {i.sha256 for i in inputs}:
        raise ProvenanceError(f"{w}: um item não pode ser entrada da própria atividade")
    status, verdict = _outcome(top)
    return Provenance(
        artifact_set_id=text(artifact_set, "id", w, IDENT),
        project=text(artifact_set, "project", w, IDENT),
        retention=choice(artifact_set, "retention", RETENTIONS, w),
        items=items,
        inputs=inputs,
        operation=text(activity, "operation", w, IDENT),
        started_at=started,
        ended_at=ended,
        runner=parse_runner(activity["runner"]),
        job=_job(activity, w),
        policies=_policies(top),
        status=status,
        verdict=verdict,
        sha256=digest(document),
    )
