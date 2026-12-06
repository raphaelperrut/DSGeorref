"""Stratification report of a validated corpus (EPIC-021): what each split holds.

For every split, the positive and negative pairs (by class) and the pairs per stratum
value; `gaps` lists the declared stratum values no pair covers, so a missing decade or
condition shows up instead of passing unnoticed. The report carries the corpus digest it
was computed from and is deterministic: same manifest, same report.
"""

from collections import Counter
from typing import Any

from .records import Manifest


def target_splits(manifest: Manifest) -> dict[str, str]:
    where = {g: s.name for s in manifest.splits for g in s.leakage_groups}
    return {
        a.asset_id: where[a.leakage_group]
        for a in manifest.assets
        if a.role == "target" and a.leakage_group in where
    }


def report(manifest: Manifest) -> dict[str, Any]:
    split_of = target_splits(manifest)
    splits: dict[str, Any] = {}
    covered: set[tuple[str, str | int]] = set()
    for split in manifest.splits:
        pairs = [p for p in manifest.pairs if split_of.get(p.target_asset_id) == split.name]
        kinds = Counter(
            p.kind if p.kind == "positive" else f"negative_{p.negative_class}" for p in pairs
        )
        strata: dict[str, dict[str, int]] = {}
        for pair in pairs:
            for key, value in pair.strata.items():
                bucket = strata.setdefault(key, {})
                bucket[str(value)] = bucket.get(str(value), 0) + 1
                covered.add((key, value))
        splits[split.name] = {
            "pairs": dict(sorted(kinds.items())),
            "strata": {k: dict(sorted(v.items())) for k, v in sorted(strata.items())},
            "contamination": split.contamination,
        }
    gaps = sorted(
        f"{k}={v}" for k, values in manifest.strata.items() for v in values if (k, v) not in covered
    )
    return {
        "corpus_id": manifest.corpus_id,
        "corpus_version": manifest.corpus_version,
        "corpus_digest": manifest.digest,
        "splits": splits,
        "gaps": gaps,
    }
