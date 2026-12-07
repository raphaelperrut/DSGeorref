"""The promotion gate 2.0 (EPIC-021 Lote 4, EPIC-028 Lote 3; REQ-FS1-010, REQ-SRG-003;
ADR-053, ADR-046): multidimensional, with no compensation between dimensions.

A candidate is promoted only when every dimension passes; a gain in one, or a good global
average, never compensates a failure in another. First the evidence must be sound,
otherwise nothing is evaluated:
- exactly one result of the profile's deciding split, plus any other splits that carry
  sentinel verdicts; every result about this exact corpus, covering its whole split once,
  with an RMSE for every accepted positive, all of the same candidate;
- the sentinel set the profile pins (version and SHA-256 of the file), valid for this
  corpus, with a verdict for every sentinel;
- the baseline the profile pins (id, version, SHA-256 of the file), of this corpus, with a
  layer for the deciding split; or none, when the profile says null (first promotion).

Dimensions, in order. Sentinel pairs are judged only by `sentinelas`; every other
dimension uses the deciding split without them, as the baseline counts it:
- `contaminacao`: the split declares no contamination, unless the profile allows it;
- `negativos`: the split holds negatives of every class the profile requires;
- `falso_aceite`: negatives accepted (the profile only allows zero);
- `aceite_fora_tolerancia`: positives accepted with RMSE above the tolerance;
- `amostra`: positives in the total and in every stratum value present, each at least
  the profile's minimum (stratified sample budget);
- `aceite_positivo`: Wilson lower bound of the share accepted within tolerance, at the
  profile's confidence, at least the floor in the total and in every stratum value;
- `nao_regressao`: in every group, the accept rate at least the baseline's minus the
  margin (passes with no baseline only when the profile names none);
- `sentinelas`: every sentinel gives its expected verdict.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .promotion_records import CONFIDENCE_Z, BenchmarkResult, Outcome, PromotionProfile
from .promotion_stats import baseline_rates, groups, wilson_lower
from .records import Manifest, Pair
from .report import target_splits
from .sentinels import SentinelSet, sentinel_violations, split_of_sentinels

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


@dataclass(frozen=True)
class Evidence:
    """What the gate 2.0 reads besides the results: the sentinel set and the baseline, each
    with the SHA-256 of the file it came from (what the profile pins)."""

    sentinels: SentinelSet
    sentinels_sha256: str
    baseline: Mapping[str, Any] | None = None
    baseline_sha256: str | None = None


def _sentinel_problems(
    manifest: Manifest, results: Sequence[BenchmarkResult], pin: tuple[str, str], ev: Evidence
) -> list[str]:
    out = []
    if (ev.sentinels.set_version, ev.sentinels_sha256) != pin:
        out.append("as sentinelas não são as que o perfil fixa (versão ou SHA-256 do arquivo)")
    violations = sentinel_violations(manifest, ev.sentinels)
    if violations:
        return out + violations
    seen = {o.pair_id for r in results for o in r.outcomes}
    where = split_of_sentinels(manifest, ev.sentinels)
    if missing := [f"{p} ({s})" for p, s in where.items() if p not in seen]:
        out.append(f"sentinela sem resultado: {', '.join(missing)}")
    return out


def _baseline_problems(manifest: Manifest, profile: PromotionProfile, ev: Evidence) -> list[str]:
    pin, document = profile.baseline, ev.baseline
    if pin is None:
        return [] if document is None else ["o perfil não nomeia baseline (null)"]
    if document is None:
        return [f"falta o baseline {pin[0]}@{pin[1]} que o perfil nomeia"]
    out = []
    found = (document.get("baseline_id"), document.get("baseline_version"), ev.baseline_sha256)
    if found != pin:
        out.append("o baseline não é o que o perfil fixa (id, versão ou SHA-256 do arquivo)")
    if document.get("corpus_digest") != manifest.digest:
        out.append("o baseline é de outro corpus")
    if profile.deciding_split not in (document.get("layers") or {}):
        out.append(f"o baseline não tem a camada {profile.deciding_split}")
    return out


def _integrity(
    manifest: Manifest, results: Sequence[BenchmarkResult], profile: PromotionProfile, ev: Evidence
) -> list[str]:
    out = []
    splits = Counter(r.split for r in results)
    if splits[profile.deciding_split] != 1:
        out.append(
            f"é preciso exatamente um resultado de {profile.deciding_split}, "
            f"a partição que o perfil usa para decidir"
        )
    out += [f"partição repetida: {s}" for s, n in sorted(splits.items()) if n > 1]
    if len({r.candidate for r in results}) > 1:
        out.append("os resultados são de candidatos diferentes")
    for result in results:
        out += [p for p in result_problems(manifest, result) if p not in out]
    out += _sentinel_problems(manifest, results, profile.sentinels, ev)
    return out + _baseline_problems(manifest, profile, ev)


def _dimension(name: str, passed: bool, observed: Any, limit: Any) -> dict[str, Any]:
    return {"dimension": name, "passed": passed, "observed": observed, "limit": limit}


def _good(outcome: Outcome, profile: PromotionProfile) -> bool:
    rmse = outcome.rmse_m
    return outcome.verdict == "accepted" and rmse is not None and rmse <= profile.rmse_tolerance_m


def _hard(
    manifest: Manifest, pairs: list[Pair], verdict: dict[str, Outcome], profile: PromotionProfile
) -> list[dict[str, Any]]:
    split = next(s for s in manifest.splits if s.name == profile.deciding_split)
    negatives = [p for p in pairs if p.kind == "negative"]
    classes = sorted({str(p.negative_class) for p in negatives})
    accepted = [
        verdict[p.pair_id]
        for p in pairs
        if p.kind == "positive" and verdict[p.pair_id].verdict == "accepted"
    ]
    false_accepts = sum(verdict[p.pair_id].verdict == "accepted" for p in negatives)
    out_of_tolerance = sum(not _good(o, profile) for o in accepted)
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
    ]


def _stratified(
    pairs: list[Pair], verdict: dict[str, Outcome], profile: PromotionProfile, ev: Evidence
) -> list[dict[str, Any]]:
    members = groups([p for p in pairs if p.kind == "positive"])
    z = CONFIDENCE_Z[profile.confidence]
    sizes = {name: len(group) for name, group in members.items()}
    rates: dict[str, dict[str, float | int]] = {}
    for name, group in members.items():
        good = sum(_good(verdict[p.pair_id], profile) for p in group)
        lower = wilson_lower(good, len(group), z)
        rates[name] = {"n": len(group), "rate": _r(good / max(len(group), 1)), "lower": _r(lower)}
    floor, minimum = profile.positive_accept_rate_min, profile.min_positives_per_stratum
    return [
        _dimension("amostra", min(sizes.values()) >= minimum, sizes, minimum),
        _dimension(
            "aceite_positivo",
            sizes["total"] > 0 and min(float(r["lower"]) for r in rates.values()) >= floor,
            rates,
            {"min": floor, "confidence": profile.confidence},
        ),
        _regression(rates, profile, ev),
    ]


def _r(value: float) -> float:
    return round(value, 4)


def _regression(
    rates: dict[str, dict[str, float | int]], profile: PromotionProfile, ev: Evidence
) -> dict[str, Any]:
    if profile.baseline is None or ev.baseline is None:
        return _dimension("nao_regressao", True, None, "sem baseline (primeira promoção)")
    layer = ev.baseline["layers"][profile.deciding_split]
    before = baseline_rates(layer, profile.rmse_tolerance_m)
    margin = profile.regression_margin
    observed = {
        name: {"candidate": rates[name]["rate"], "baseline": _r(before[name])}
        for name in rates
        if name in before
    }
    passed = all(float(v["candidate"]) >= v["baseline"] - margin for v in observed.values())
    return _dimension("nao_regressao", passed, observed, {"margin": margin})


def _sentinels(results: Sequence[BenchmarkResult], ev: Evidence) -> dict[str, Any]:
    verdict = {o.pair_id: o.verdict for r in results for o in r.outcomes}
    broken = [s.pair_id for s in ev.sentinels.sentinels if verdict[s.pair_id] != s.expect]
    total = len(ev.sentinels.sentinels)
    observed = {"held": total - len(broken), "total": total, "broken": broken}
    return _dimension("sentinelas", not broken, observed, "todas")


def decide(
    manifest: Manifest,
    results: Sequence[BenchmarkResult],
    profile: PromotionProfile,
    evidence: Evidence,
) -> dict[str, Any]:
    """The decision: PROMOTE only when the evidence is sound and every dimension passes."""
    problems = _integrity(manifest, results, profile, evidence)
    dimensions: list[dict[str, Any]] = []
    if not problems:
        result = next(r for r in results if r.split == profile.deciding_split)
        split_of, skip = target_splits(manifest), {s.pair_id for s in evidence.sentinels.sentinels}
        pairs = [
            p
            for p in manifest.pairs
            if split_of.get(p.target_asset_id) == result.split and p.pair_id not in skip
        ]
        verdict = {o.pair_id: o for o in result.outcomes}
        dimensions = _hard(manifest, pairs, verdict, profile)
        dimensions += _stratified(pairs, verdict, profile, evidence)
        dimensions.append(_sentinels(results, evidence))
    failed = [d["dimension"] for d in dimensions if not d["passed"]]
    contamination = next(
        s.contamination for s in manifest.splits if s.name == profile.deciding_split
    )
    name, version, sha = results[0].candidate if results else ("", "", "")
    return {
        "decision": PROMOTE if not problems and not failed else REJECT,
        "contaminated": contamination is not None,
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "split": profile.deciding_split,
        "candidate": {"name": name, "version": version, "sha256": sha},
        "profile": {"profile_id": profile.profile_id, "profile_version": profile.profile_version},
        "baseline": None
        if profile.baseline is None
        else dict(
            zip(("baseline_id", "baseline_version", "sha256"), profile.baseline, strict=True)
        ),
        "sentinels": dict(zip(("set_version", "sha256"), profile.sentinels, strict=True)),
        "problems": problems,
        "dimensions": dimensions,
        "failed": failed,
    }
