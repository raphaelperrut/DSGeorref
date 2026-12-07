"""Versioned scientific baselines (EPIC-028 Lote 2, REQ-SRG-001, ADR-053).

A baseline is what one candidate achieved on one exact corpus, written once and never
changed: a new measurement is a new version. It is layered, the layers kept apart:

- one layer per split the candidate ran on (`development`, `validation_protected`,
  `holdout_blind`), each with the SHA-256 of the benchmark-result it came from, the
  contamination the manifest declares and, for the total and for every declared stratum
  value, the counts of positives, accepted, abstained, negatives and negatives accepted,
  plus the sorted RMSEs of the accepted positives (enough to count them within any
  tolerance, without saying which pair is which);
- the sentinel layer: every sentinel with its expected and observed verdict. A sentinel
  pair is counted only there, never in its split's layer, so the layers never overlap.

Every result must be about this corpus digest, cover its whole split, be of the same
candidate and come once per split; every sentinel must have a verdict. Fail-closed.
"""

import re
from collections.abc import Mapping
from typing import Any

from .manifest import digest
from .promotion import result_problems
from .promotion_records import BenchmarkResult, Outcome, parse_result
from .records import SPLITS, CorpusError, Manifest, Pair
from .sentinels import SEMVER, SentinelSet, sentinel_violations, split_of_sentinels

BASELINE_SCHEMA_VERSION = "1.0.0"
BASELINE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
DATE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")


def _empty() -> dict[str, Any]:
    return {
        "positives": 0,
        "accepted": 0,
        "abstained": 0,
        "accepted_rmse_m": [],
        "negatives": 0,
        "negatives_accepted": 0,
    }


def _add(bucket: dict[str, Any], pair: Pair, outcome: Outcome) -> None:
    accepted = outcome.verdict == "accepted"
    if pair.kind == "positive":
        bucket["positives"] += 1
        bucket["accepted"] += accepted
        if accepted:
            bucket["accepted_rmse_m"].append(round(float(outcome.rmse_m or 0.0), 6))
    else:
        bucket["negatives"] += 1
        bucket["negatives_accepted"] += accepted
    bucket["abstained"] += outcome.verdict == "abstained"


def _layer(
    manifest: Manifest, entry: tuple[BenchmarkResult, str], skip: set[str]
) -> dict[str, Any]:
    result, sha = entry
    pairs = {p.pair_id: p for p in manifest.pairs}
    strata = {"total": _empty()}
    strata |= {
        f"{k}={v}": _empty() for k, values in sorted(manifest.strata.items()) for v in values
    }
    for outcome in result.outcomes:
        if outcome.pair_id in skip:
            continue
        pair = pairs[outcome.pair_id]
        for key in ("total", *(f"{k}={v}" for k, v in pair.strata.items())):
            _add(strata.setdefault(key, _empty()), pair, outcome)
    for bucket in strata.values():
        bucket["accepted_rmse_m"].sort()
    split = next(s for s in manifest.splits if s.name == result.split)
    return {"result_sha256": sha, "contamination": split.contamination, "strata": strata}


def _sentinel_layer(sentinels: SentinelSet, verdicts: Mapping[str, str]) -> dict[str, Any]:
    rows = [
        {
            "pair_id": s.pair_id,
            "expect": s.expect,
            "verdict": verdicts[s.pair_id],
            "held": verdicts[s.pair_id] == s.expect,
        }
        for s in sentinels.sentinels
    ]
    return {
        "set_version": sentinels.set_version,
        "set_sha256": sentinels.digest,
        "total": len(rows),
        "held": sum(r["held"] for r in rows),
        "broken": [r["pair_id"] for r in rows if not r["held"]],
        "outcomes": rows,
    }


def _results(
    manifest: Manifest, documents: list[Mapping[str, Any]]
) -> dict[str, tuple[BenchmarkResult, str]]:
    if not documents:
        raise CorpusError("baseline: ao menos um resultado de benchmark")
    parsed = [(parse_result(d), digest(d)) for d in documents]
    problems = [p for result, _ in parsed for p in result_problems(manifest, result)]
    splits = [result.split for result, _ in parsed]
    problems += [
        f"partição repetida: {s}" for s in sorted({s for s in splits if splits.count(s) > 1})
    ]
    if len({result.candidate for result, _ in parsed}) > 1:
        problems.append("os resultados são de candidatos diferentes")
    if problems:
        raise CorpusError("; ".join(problems))
    return {result.split: (result, sha) for result, sha in parsed}


def baseline(
    manifest: Manifest,
    sentinels: SentinelSet,
    documents: list[Mapping[str, Any]],
    identity: Mapping[str, str],
) -> dict[str, Any]:
    """`identity`: baseline_id, baseline_version (MAJOR.MINOR.PATCH), created (date)."""
    if not BASELINE_ID.match(identity["baseline_id"]):
        raise CorpusError("baseline: baseline_id usa minúsculas, dígitos e hífen")
    if not SEMVER.match(identity["baseline_version"]):
        raise CorpusError("baseline: baseline_version deve ser MAJOR.MINOR.PATCH")
    if not DATE.match(identity["created"]):
        raise CorpusError("baseline: created deve ser AAAA-MM-DD")
    if problems := sentinel_violations(manifest, sentinels):
        raise CorpusError("; ".join(problems))
    by_split = _results(manifest, documents)
    verdicts = {o.pair_id: o.verdict for result, _ in by_split.values() for o in result.outcomes}
    where = split_of_sentinels(manifest, sentinels)
    if missing := [f"{p} ({where[p]})" for p in where if p not in verdicts]:
        raise CorpusError(f"sentinela sem resultado: {', '.join(missing)}")
    name, version, sha = next(iter(by_split.values()))[0].candidate
    return {
        "schema_version": BASELINE_SCHEMA_VERSION,
        "baseline_id": identity["baseline_id"],
        "baseline_version": identity["baseline_version"],
        "created": identity["created"],
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "candidate": {"name": name, "version": version, "sha256": sha},
        "layers": {
            split: _layer(manifest, by_split[split], set(where))
            for split in SPLITS
            if split in by_split
        },
        "sentinels": _sentinel_layer(sentinels, verdicts),
    }
