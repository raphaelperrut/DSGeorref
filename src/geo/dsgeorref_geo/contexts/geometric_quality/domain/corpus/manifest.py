"""The corpus manifest (EPIC-021, ADR-053): what a versioned scientific corpus holds.

The manifest lives in the repository; images and ground control points live outside it,
under the directory named by `storage.root_env`, and are identified by SHA-256 only.
`parse` turns the JSON document into frozen records and fails closed on any missing or
mistyped field; the cross-record invariants are in `invariants`. The corpus version is
the SHA-256 of the canonical JSON (`digest`), so two manifests with the same version
string but different content can never be mistaken for each other.
"""

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from .records import (
    PURPOSES,
    READ_VERSIONS,
    SPLITS,
    Asset,
    CorpusError,
    GcpSet,
    Manifest,
    Pair,
    Source,
    Split,
)

Document = Mapping[str, Any]


def canonical(document: Document) -> bytes:
    """Sorted keys, no spaces, ASCII: what the corpus digest covers."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(document: Document) -> str:
    return hashlib.sha256(canonical(document)).hexdigest()


def _field(record: Document, key: str, kind: type | tuple[type, ...], where: str) -> Any:
    if key not in record:
        raise CorpusError(f"{where}: campo obrigatório ausente: {key}")
    value = record[key]
    if not isinstance(value, kind) or isinstance(value, bool):
        raise CorpusError(f"{where}: campo {key} com tipo inválido")
    return value


def _optional(record: Document, key: str, kind: type | tuple[type, ...], where: str) -> Any:
    return _field(record, key, kind, where) if key in record else None


def _source(record: Document) -> Source:
    where = f"source {record.get('source_id')}"
    rights = _field(record, "rights", Mapping, where)
    return Source(
        source_id=_field(record, "source_id", str, where),
        kind=_field(record, "kind", str, where),
        custodian=_field(record, "custodian", str, where),
        license=_field(rights, "license", str, where),
        owner=_field(rights, "owner", str, where),
    )


def _asset(record: Document) -> Asset:
    where = f"asset {record.get('asset_id')}"
    return Asset(
        asset_id=_field(record, "asset_id", str, where),
        role=_field(record, "role", str, where),
        source_id=_field(record, "source_id", str, where),
        path=_field(record, "path", str, where),
        sha256=_field(record, "sha256", str, where),
        bytes=_field(record, "bytes", int, where),
        decade=_field(record, "decade", int, where),
        leakage_group=_optional(record, "leakage_group", str, where),
        gsd_m=_gsd(record, where),
    )


def _gsd(record: Document, where: str) -> float | None:
    value = _optional(record, "gsd_m", (int, float), where)
    if value is not None and not value > 0:
        raise CorpusError(f"{where}: gsd_m deve ser positivo")
    return None if value is None else float(value)


def _gcp_set(record: Document) -> GcpSet:
    where = f"gcp_set {record.get('gcp_set_id')}"
    return GcpSet(
        gcp_set_id=_field(record, "gcp_set_id", str, where),
        target_asset_id=_field(record, "target_asset_id", str, where),
        reference_asset_id=_field(record, "reference_asset_id", str, where),
        path=_field(record, "path", str, where),
        sha256=_field(record, "sha256", str, where),
        points=_field(record, "points", int, where),
    )


def _window(record: Document | None, where: str) -> tuple[str, float, float, float, float] | None:
    if record is None:
        return None
    bounds = _field(record, "bounds", list, where)
    if len(bounds) != 4 or any(
        isinstance(v, bool) or not isinstance(v, (int, float)) for v in bounds
    ):
        raise CorpusError(f"{where}: reference_window.bounds são 4 números")
    xmin, ymin, xmax, ymax = (float(v) for v in bounds)
    return (_field(record, "crs", str, where), xmin, ymin, xmax, ymax)


def _turn(record: Document, where: str) -> float:
    place = _optional(record, "approximate_location", Mapping, where) or {}
    turn = _optional(place, "turn_deg", (int, float), where) or 0.0
    if not -180 <= turn <= 180:
        raise CorpusError(f"{where}: turn_deg entre -180 e 180")
    return float(turn)


def _pair(record: Document) -> Pair:
    where = f"pair {record.get('pair_id')}"
    strata = _field(record, "strata", Mapping, where)
    return Pair(
        pair_id=_field(record, "pair_id", str, where),
        kind=_field(record, "kind", str, where),
        negative_class=_optional(record, "negative_class", str, where),
        target_asset_id=_field(record, "target_asset_id", str, where),
        reference_asset_id=_field(record, "reference_asset_id", str, where),
        gcp_set_id=_optional(record, "gcp_set_id", str, where),
        strata=dict(strata),
        window=_window(_optional(record, "reference_window", Mapping, where), where),
        turn_deg=_turn(record, where),
    )


def _splits(record: Document) -> tuple[Split, ...]:
    out = []
    for name in SPLITS:
        split = _field(record, name, Mapping, f"split {name}")
        groups = _field(split, "leakage_groups", list, f"split {name}")
        contamination = _optional(split, "contamination", str, f"split {name}")
        out.append(Split(name, tuple(groups), contamination))
    return tuple(out)


def parse(document: Document) -> Manifest:
    """Structural parse; raises CorpusError. Call `invariants.validate` before using it."""
    version = document.get("schema_version")
    if version not in READ_VERSIONS:
        raise CorpusError(f"schema_version deve ser uma de {', '.join(READ_VERSIONS)}")
    purpose = document.get("purpose", "benchmark")
    if purpose not in PURPOSES or (version == READ_VERSIONS[0] and "purpose" in document):
        raise CorpusError("purpose deve ser benchmark ou operational (a partir da 1.2.0)")
    storage = _field(document, "storage", Mapping, "manifest")
    if storage.get("in_repository") is not False:
        raise CorpusError("os dados do corpus não podem estar no repositório")
    strata = _field(document, "strata", Mapping, "manifest")
    return Manifest(
        corpus_id=_field(document, "corpus_id", str, "manifest"),
        corpus_version=_field(document, "corpus_version", str, "manifest"),
        root_env=_field(storage, "root_env", str, "storage"),
        strata={key: tuple(values) for key, values in strata.items()},
        sources=tuple(_source(r) for r in _field(document, "sources", list, "manifest")),
        assets=tuple(_asset(r) for r in _field(document, "assets", list, "manifest")),
        gcp_sets=tuple(_gcp_set(r) for r in _field(document, "gcp_sets", list, "manifest")),
        pairs=tuple(_pair(r) for r in _field(document, "pairs", list, "manifest")),
        splits=_splits(_field(document, "splits", Mapping, "manifest")),
        digest=digest(document),
        purpose=str(purpose),
    )
