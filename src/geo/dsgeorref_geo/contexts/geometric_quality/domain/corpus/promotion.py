"""The promotion gate (EPIC-021 Lote 4, REQ-FS1-010, ADR-053, ADR-046): multidimensional.

A candidate is promoted only when its result on the profile's deciding split passes
every dimension; a gain in one never compensates a failure in another. The result must
first be about this exact corpus (same digest) and cover every pair of the split exactly
once, with an RMSE for every accepted positive; otherwise nothing is evaluated.

Dimensions, in order:
- `contaminacao`: the deciding split declares no contamination, unless the profile
  explicitly allows it (the decision then says it is contaminated);
- `negativos`: the split holds negatives of every class the profile requires;
- `falso_aceite`: negatives accepted (the profile only allows zero);
- `aceite_fora_tolerancia`: positives accepted with RMSE above the tolerance;
- `aceite_positivo`: share of positives accepted within tolerance, overall and for every
  stratum value present in the split (the stratified dimension).
"""

from collections import Counter
from typing import Any

from .promotion_records import BenchmarkResult, Outcome, PromotionProfile
from .records import Manifest, Pair
from .report import target_splits

PROMOTE, REJECT = "PROMOTE", "REJECT"


def result_problems(manifest: Manifest, result: BenchmarkResult) -> list[str]:
    """The result is about this corpus and covers every pair of its split exactly once,
    with an RMSE for every accepted positive (also what a baseline requires)."""
    out = []
    if (result.corpus_id, result.corpus_digest) != (manifest.corpus_id, manifest.digest):
        out.append("o resultado não é deste corpus (corpus_id ou corpus_digest diferem)")
    split_of = target_splits(manifest)
    expected = {
        p.pair_id for p in manifest.pairs if split_of.get(p.target_asset_id) == result.split
    }
    seen = Counter(o.pair_id for o in result.outcomes)
    out += [f"par repetido no resultado: {k}" for k, n in sorted(seen.items()) if n > 1]
    out += [f"par fora da partição: {k}" for k in sorted(set(seen) - expected)]
    out += [f"par sem resultado: {k}" for k in sorted(expected - set(seen))]
    positive = {p.pair_id for p in manifest.pairs if p.kind == "positive"}
    out += [
        f"positivo aceito sem rmse_m: {o.pair_id}"
        for o in result.outcomes
        if o.pair_id in positive and o.verdict == "accepted" and o.rmse_m is None
    ]
    return out


def _integrity(manifest: Manifest, result: BenchmarkResult, profile: PromotionProfile) -> list[str]:
    out = result_problems(manifest, result)
    if result.split != profile.deciding_split:
        out.append(f"o resultado é de {result.split}; o perfil decide por {profile.deciding_split}")
    return out


def _dimension(name: str, passed: bool, observed: Any, limit: Any) -> dict[str, Any]:
    return {"dimension": name, "passed": passed, "observed": observed, "limit": limit}


def _good(outcome: Outcome, profile: PromotionProfile) -> bool:
    rmse = outcome.rmse_m
    return outcome.verdict == "accepted" and rmse is not None and rmse <= profile.rmse_tolerance_m


def _rates(
    positives: list[Pair], verdict: dict[str, Outcome], profile: PromotionProfile
) -> dict[str, float]:
    groups: dict[str, list[Pair]] = {"total": positives}
    for pair in positives:
        for key, value in pair.strata.items():
            groups.setdefault(f"{key}={value}", []).append(pair)
    return {
        name: round(sum(_good(verdict[p.pair_id], profile) for p in members) / len(members), 4)
        for name, members in sorted(groups.items())
    }


def _dimensions(
    manifest: Manifest, result: BenchmarkResult, profile: PromotionProfile
) -> list[dict[str, Any]]:
    split = next(s for s in manifest.splits if s.name == result.split)
    split_of = target_splits(manifest)
    pairs = [p for p in manifest.pairs if split_of.get(p.target_asset_id) == result.split]
    verdict = {o.pair_id: o for o in result.outcomes}
    negatives = [p for p in pairs if p.kind == "negative"]
    positives = [p for p in pairs if p.kind == "positive"]
    classes = sorted({str(p.negative_class) for p in negatives})
    accepted = [verdict[p.pair_id] for p in positives if verdict[p.pair_id].verdict == "accepted"]
    false_accepts = sum(verdict[p.pair_id].verdict == "accepted" for p in negatives)
    out_of_tolerance = sum(not _good(o, profile) for o in accepted)
    rates = _rates(positives, verdict, profile)
    floor = profile.positive_accept_rate_min
    return [
        _dimension(
            "contaminacao",
            split.contamination is None or profile.allow_contamination,
            split.contamination,
            "permitida" if profile.allow_contamination else "nenhuma",
        ),
        _dimension(
            "negativos",
            set(profile.negative_classes_required) <= set(classes),
            classes,
            list(profile.negative_classes_required),
        ),
        _dimension(
            "falso_aceite",
            false_accepts <= profile.false_accepts_max,
            false_accepts,
            profile.false_accepts_max,
        ),
        _dimension(
            "aceite_fora_tolerancia",
            out_of_tolerance <= profile.out_of_tolerance_accepts_max,
            out_of_tolerance,
            profile.out_of_tolerance_accepts_max,
        ),
        _dimension(
            "aceite_positivo", bool(positives) and min(rates.values()) >= floor, rates, floor
        ),
    ]


def decide(
    manifest: Manifest, result: BenchmarkResult, profile: PromotionProfile
) -> dict[str, Any]:
    """The decision: PROMOTE only when the result is sound and every dimension passes."""
    problems = _integrity(manifest, result, profile)
    dimensions = [] if problems else _dimensions(manifest, result, profile)
    failed = [d["dimension"] for d in dimensions if not d["passed"]]
    contamination = next(
        s.contamination for s in manifest.splits if s.name == profile.deciding_split
    )
    name, version, sha = result.candidate
    return {
        "decision": PROMOTE if not problems and not failed else REJECT,
        "contaminated": contamination is not None,
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "split": profile.deciding_split,
        "candidate": {"name": name, "version": version, "sha256": sha},
        "profile": {"profile_id": profile.profile_id, "profile_version": profile.profile_version},
        "problems": problems,
        "dimensions": dimensions,
        "failed": failed,
    }
