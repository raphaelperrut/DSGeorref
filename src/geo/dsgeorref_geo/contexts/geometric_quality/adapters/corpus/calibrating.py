"""`dsgeorref ops sgv-calibrate MANIFEST --candidates DIR --verdicts DIR [--candidates DIR
--verdicts DIR ...] --sgv-profile FILE --tolerance M [--budget N] --out FILE [--root DIR]`
(EPIC-025 Lote 4, BP-002).

Writes the calibration report of the SGV profile from one or more runs of the development
split (for example the manifest windows and the search windows): each `--candidates`
folder of `ops georef-run`, paired in order with the `--verdicts` folder `ops
georef-verify` wrote for it under that very profile. Every run must be of this corpus,
of the same matching profile and of the profile given; every pair must belong to
`development` (the other splits stay for the promotion gate). The error against the
Owner's points comes from `georef-evaluate`; hard gates and metrics from each verdict.
Exit 0: report written (a false accept beyond the budget is a result, and promotion
refuses it); 3: some run or pair could not be read, nothing written; 1: unusable input.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...domain import corpus, sgv
from ...domain.corpus.report import target_splits
from .checking import load
from .evaluating import evaluate_file

OK, PROBLEMS, UNUSABLE = 0, 3, 1


def _samples(
    manifest: corpus.Manifest, run: tuple[Path, Path], label: str, evaluation: Mapping[str, Any]
) -> list[sgv.Sample]:
    split_of = target_splits(manifest)
    target = {p.pair_id: p.target_asset_id for p in manifest.pairs}
    samples = []
    for row in evaluation["pairs"]:
        if split_of.get(target[row["pair_id"]]) != sgv.calibration.CALIBRATION_SPLIT:
            raise corpus.CorpusError(f"{row['pair_id']}: a calibração usa só development")
        verdict = load(run[1] / f"{row['pair_id']}.json", "veredito")
        samples.append(
            sgv.Sample(
                run=label,
                pair_id=row["pair_id"],
                kind=row["kind"],
                rmse_m=row.get("rmse_m"),
                hard_passed=all(g["passed"] for g in verdict["hard_gates"]),
                metrics={k: v["value"] for k, v in verdict["metrics"].items()},
            )
        )
    return samples


def _run(
    manifest_path: Path, run: tuple[Path, Path], root: Path | None, env: Mapping[str, str], sha: str
) -> tuple[dict[str, Any], Mapping[str, Any]]:
    summary = load(run[1] / "verify.json", "verify.json")
    if summary.get("sgv_profile", {}).get("sha256") != sha:
        raise corpus.CorpusError(f"{run[1].name}: vereditos de outro perfil do SGV")
    evaluation, code = evaluate_file(manifest_path, run[0], root, env, run[1])
    if code != OK:
        raise corpus.CorpusError(f"{run[0].name}: " + "; ".join(evaluation["problems"][:3]))
    return evaluation, summary["run_profile"]


def calibrate_file(
    manifest_path: Path,
    runs: list[tuple[Path, Path]],
    profile_path: Path,
    options: Mapping[str, Any],
    env: Mapping[str, str],
) -> tuple[dict[str, Any], int]:
    """`options`: tolerance_m, budget, out, root."""
    try:
        manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
        profile = sgv.parse_sgv_profile(load(profile_path, "perfil do SGV"))
        if not runs:
            raise corpus.CorpusError("informe ao menos um par --candidates/--verdicts")
    except (ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    try:
        samples, matching = [], []
        for run in runs:
            evaluation, run_profile = _run(
                manifest_path, run, options.get("root"), env, profile.sha256
            )
            matching.append(run_profile)
            samples += _samples(manifest, run, run[0].name, evaluation)
        if any(m != matching[0] for m in matching):
            raise corpus.CorpusError("as rodadas usam perfis de matching diferentes")
        context = {
            "corpus_id": manifest.corpus_id,
            "corpus_digest": manifest.digest,
            "matching_profile": matching[0],
        }
        report = sgv.calibration_report(
            samples, profile, context, options["tolerance_m"], options.get("budget", 0)
        )
        out = Path(options["out"])
        out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [str(error)]}, PROBLEMS
    keys = ("candidates", "good", "false_accepts", "within_budget", "outcome", "profile")
    return {
        "ok": True,
        "report": str(out),
        "sha256": sgv.check_report(report),
        **{k: report[k] for k in keys},
    }, OK
