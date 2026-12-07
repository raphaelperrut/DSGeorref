"""The sentinel set of a corpus (EPIC-028 Lote 2, REQ-SRG-001, ADR-053).

Sentinels are a few pairs whose verdict is known and must never change: a hard negative
that must stay rejected, a clean positive that must stay accepted. They are a layer of
their own, between development (where a candidate is tuned) and the blind promotion set
(which nobody looks at): a sentinel never lives in `holdout_blind`, so the blind set
stays blind. The set lives in its own versioned file, bound to the corpus digest, so
changing the corpus or the sentinels is always a new version, never a silent edit.
"""

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .manifest import digest
from .promotion_records import _get
from .records import CorpusError, Manifest
from .report import target_splits

SENTINEL_SCHEMA_VERSION = "1.0.0"
EXPECTED = {"positive": "accepted", "negative": "rejected"}
SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


@dataclass(frozen=True)
class Sentinel:
    pair_id: str
    expect: str
    reason: str


@dataclass(frozen=True)
class SentinelSet:
    corpus_id: str
    corpus_digest: str
    set_version: str
    sentinels: tuple[Sentinel, ...]
    digest: str  # SHA-256 of the canonical document: what a baseline records


def _sentinel(record: Any) -> Sentinel:
    where = f"sentinela {record.get('pair_id') if isinstance(record, Mapping) else '?'}"
    expect = _get(record, "expect", str, where)
    if expect not in ("accepted", "rejected"):
        raise CorpusError(f"{where}: expect deve ser accepted ou rejected")
    reason = _get(record, "reason", str, where)
    if not reason.strip():
        raise CorpusError(f"{where}: reason não pode ser vazio")
    return Sentinel(_get(record, "pair_id", str, where), expect, reason)


def parse_sentinels(document: Any) -> SentinelSet:
    where = "conjunto de sentinelas"
    if _get(document, "schema_version", str, where) != SENTINEL_SCHEMA_VERSION:
        raise CorpusError(f"{where}: schema_version deve ser {SENTINEL_SCHEMA_VERSION}")
    version = _get(document, "set_version", str, where)
    if not SEMVER.match(version):
        raise CorpusError(f"{where}: set_version deve ser MAJOR.MINOR.PATCH")
    records = _get(document, "sentinels", list, where)
    if not records:
        raise CorpusError(f"{where}: ao menos uma sentinela")
    return SentinelSet(
        corpus_id=_get(document, "corpus_id", str, where),
        corpus_digest=_get(document, "corpus_digest", str, where),
        set_version=version,
        sentinels=tuple(_sentinel(r) for r in records),
        digest=digest(document),
    )


def sentinel_violations(manifest: Manifest, sentinels: SentinelSet) -> list[str]:
    out = []
    if (sentinels.corpus_id, sentinels.corpus_digest) != (manifest.corpus_id, manifest.digest):
        out.append("as sentinelas não são deste corpus (corpus_id ou corpus_digest diferem)")
    seen = Counter(s.pair_id for s in sentinels.sentinels)
    out += [f"sentinela repetida: {k}" for k, n in sorted(seen.items()) if n > 1]
    pairs = {p.pair_id: p for p in manifest.pairs}
    split_of = target_splits(manifest)
    for sentinel in sentinels.sentinels:
        pair = pairs.get(sentinel.pair_id)
        if pair is None:
            out.append(f"sentinela fora do corpus: {sentinel.pair_id}")
        elif split_of.get(pair.target_asset_id) == "holdout_blind":
            out.append(f"sentinela na partição cega: {sentinel.pair_id} (o cego continua cego)")
        elif sentinel.expect != EXPECTED[pair.kind]:
            out.append(
                f"sentinela {sentinel.pair_id}: um par {pair.kind} só pode esperar "
                f"{EXPECTED[pair.kind]}"
            )
    return out


def split_of_sentinels(manifest: Manifest, sentinels: SentinelSet) -> dict[str, str]:
    split_of = target_splits(manifest)
    target = {p.pair_id: p.target_asset_id for p in manifest.pairs}
    return {s.pair_id: split_of[target[s.pair_id]] for s in sentinels.sentinels}
