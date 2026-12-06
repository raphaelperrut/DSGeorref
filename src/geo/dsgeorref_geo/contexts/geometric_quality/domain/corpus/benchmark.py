"""An evaluation with SGV verdicts -> the benchmark-result the promotion gate reads
(EPIC-024 Lote 4, REQ-FS1-010).

The candidate under promotion is the pipeline and the verifier together: its name and
version are the matching profile's, and its SHA-256 binds the matching profile's, the SGV
profile's and the verifier version, so a different threshold is a different candidate.
The SGV's `reviewable` is the gate's `abstained`: review is never acceptance. Each
outcome carries the RMSE on the Owner's points when the pair is a measured positive. A
pair of the split without a verdict is refused here; a pair that never ran is left out,
and the gate itself rejects the result for it ("par sem resultado").
"""

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from .promotion_records import RESULT_SCHEMA_VERSION, parse_result
from .records import CorpusError, Manifest
from .report import target_splits

GATE_VERDICT = {"accepted": "accepted", "reviewable": "abstained", "rejected": "rejected"}


def candidate_identity(
    run_profile: Mapping[str, Any], sgv_profile: Mapping[str, Any], verifier_version: str
) -> dict[str, str]:
    body = {
        "matching_profile_sha256": run_profile["sha256"],
        "sgv_profile_sha256": sgv_profile["sha256"],
        "verifier_version": verifier_version,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return {
        "name": str(run_profile["profile_id"]),
        "version": str(run_profile["profile_version"]),
        "sha256": hashlib.sha256(canonical.encode()).hexdigest(),
    }


def benchmark_result(
    manifest: Manifest,
    rows: list[Mapping[str, Any]],
    split: str,
    candidate: Mapping[str, str],
) -> dict[str, Any]:
    split_of = target_splits(manifest)
    target = {p.pair_id: p.target_asset_id for p in manifest.pairs}
    mine = [r for r in rows if split_of.get(target[r["pair_id"]]) == split]
    if unverified := [r["pair_id"] for r in mine if "verdict" not in r]:
        raise CorpusError(f"par sem veredito do SGV: {', '.join(unverified)}")
    outcomes = []
    for row in mine:
        outcome: dict[str, Any] = {
            "pair_id": row["pair_id"],
            "verdict": GATE_VERDICT[row["verdict"]],
        }
        if row["kind"] == "positive" and row.get("rmse_m") is not None:
            outcome["rmse_m"] = row["rmse_m"]
        outcomes.append(outcome)
    document = {
        "schema_version": RESULT_SCHEMA_VERSION,
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "candidate": dict(candidate),
        "split": split,
        "outcomes": outcomes,
    }
    parse_result(document)  # fail-closed: what is written is what the gate reads
    return document
