"""The registry log: an append-only, hash-chained list of lifecycle events.

A registry is one JSON document (`registry.json`): its kind (`official`, the profiles the
project ships, or `custom`, an instance's audited clones) and its events, numbered from 1.
Each event carries `chain`, the SHA-256 of the previous event's chain (empty for the
first) joined to the canonical JSON of the event itself, so editing, removing or
reordering any past event breaks every chain after it. `append` is the only way to add
one; nothing rewrites the log.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..sgv.errors import SgvError

REGISTRY_SCHEMA_VERSION = "1.0.0"
KINDS = ("official", "custom")
EVENTS = ("registered", "promoted", "retired")
TOP_KEYS = ("schema_version", "registry_id", "kind", "events")
EVENT_KEYS = ("seq", "at", "event", "profile", "path", "by", "reason", "evidence", "chain")
REF_KEYS = ("profile_id", "profile_version", "sha256")
EVIDENCE_KEYS = ("calibration_report_sha256", "gate_decision_sha256")
HEX64 = re.compile(r"^[a-f0-9]{64}$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
PATH = re.compile(r"^profiles/[a-z0-9][a-z0-9-]{1,79}@[0-9]+\.[0-9]+\.[0-9]+\.json$")
ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")

Ref = tuple[str, str, str]  # profile_id, profile_version, sha256


@dataclass(frozen=True)
class Event:
    seq: int
    at: str
    event: str
    profile: Ref
    path: str | None  # only on `registered`
    by: str
    reason: str
    evidence: Mapping[str, str] | None  # only on `promoted`
    chain: str


@dataclass(frozen=True)
class Registry:
    registry_id: str
    kind: str
    events: tuple[Event, ...]


def _chain(previous: str, body: Mapping[str, Any]) -> str:
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256((previous + canonical).encode()).hexdigest()


def _keys(record: Any, keys: tuple[str, ...], where: str) -> Mapping[str, Any]:
    if not isinstance(record, Mapping) or set(record) != set(keys):
        raise SgvError(f"{where}: chaves devem ser exatamente {', '.join(keys)}")
    return record


def _text(
    record: Mapping[str, Any], key: str, where: str, pattern: re.Pattern[str] | None = None
) -> str:
    value = record[key]
    if not isinstance(value, str) or not value.strip() or (pattern and not pattern.match(value)):
        raise SgvError(f"{where}: {key} ausente ou inválido")
    return value


def _ref(record: Any, where: str) -> Ref:
    ref = _keys(record, REF_KEYS, where)
    return (
        _text(ref, "profile_id", where, ID),
        _text(ref, "profile_version", where, re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")),
        _text(ref, "sha256", where, HEX64),
    )


def _shape(record: Mapping[str, Any], kind: str, where: str) -> None:
    """Which optional fields each event carries: a path to register, evidence to promote."""
    path, evidence = record["path"], record["evidence"]
    if (record["event"] == "registered") != (path is not None):
        raise SgvError(f"{where}: path existe só no evento registered")
    if path is not None and not PATH.match(str(path)):
        raise SgvError(f"{where}: path deve ser profiles/<id>@<versão>.json")
    if (record["event"] == "promoted") != (evidence is not None):
        raise SgvError(f"{where}: evidence existe só no evento promoted")
    if evidence is not None:
        section = _keys(evidence, EVIDENCE_KEYS, f"{where}.evidence")
        for key in EVIDENCE_KEYS:
            _text(section, key, f"{where}.evidence", HEX64)
    if record["event"] == "promoted" and kind != "official":
        raise SgvError(f"{where}: só o registro oficial promove perfis")


def _event(record: Any, seq: int, previous: str, kind: str) -> Event:
    where = f"registro, evento {seq}"
    event = _keys(record, EVENT_KEYS, where)
    if event["seq"] != seq or isinstance(event["seq"], bool):
        raise SgvError(f"{where}: seq fora de ordem")
    if event["event"] not in EVENTS:
        raise SgvError(f"{where}: evento deve ser {', '.join(EVENTS)}")
    _shape(event, kind, where)
    body = {k: v for k, v in event.items() if k != "chain"}
    if event["chain"] != _chain(previous, body):
        raise SgvError(f"{where}: cadeia de hashes quebrada (o registro foi alterado)")
    return Event(
        seq=seq,
        at=_text(event, "at", where, DATE),
        event=event["event"],
        profile=_ref(event["profile"], f"{where}.profile"),
        path=event["path"],
        by=_text(event, "by", where),
        reason=_text(event, "reason", where),
        evidence=None if event["evidence"] is None else dict(event["evidence"]),
        chain=event["chain"],
    )


def parse_registry(document: Any) -> Registry:
    w = "registro de QualityProfiles"
    top = _keys(document, TOP_KEYS, w)
    if top["schema_version"] != REGISTRY_SCHEMA_VERSION:
        raise SgvError(f"{w}: schema_version deve ser {REGISTRY_SCHEMA_VERSION}")
    if top["kind"] not in KINDS:
        raise SgvError(f"{w}: kind deve ser official ou custom")
    if not isinstance(top["events"], list):
        raise SgvError(f"{w}: events deve ser uma lista")
    events, previous = [], ""
    for seq, record in enumerate(top["events"], start=1):
        events.append(_event(record, seq, previous, top["kind"]))
        previous = events[-1].chain
    return Registry(_text(top, "registry_id", w, ID), top["kind"], tuple(events))


def append(document: Mapping[str, Any], record: Mapping[str, Any]) -> dict[str, Any]:
    """The registry document with one more event, numbered and chained; checked whole."""
    registry = parse_registry(document)
    previous = registry.events[-1].chain if registry.events else ""
    body = {**{k: v for k, v in record.items() if k not in ("seq", "chain")}}
    body["seq"] = len(registry.events) + 1
    out = {**document, "events": [*document["events"], {**body, "chain": _chain(previous, body)}]}
    parse_registry(out)
    return out
