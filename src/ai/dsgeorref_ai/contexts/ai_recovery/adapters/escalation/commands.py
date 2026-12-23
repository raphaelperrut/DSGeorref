"""`ops georef-escalate MANIFEST --classic DIR --verdicts DIR --profile FILE --out DIR
--modelpack FILE --pack-dir DIR --registry FILE [--root DIR] [--search DIR] [--masks DIR]
[--max-pairs N] [--keypoints N] [--threads N]` (EPIC-050 Lote 3, ADR-051).

The classic run (`ops georef-run`) and its verdicts (`ops georef-verify`) are the
checkpoint; for the semi-dense LoFTR pack it is the sparse matcher's run instead (`--classic`
takes it, ADR-074). Every pair of that run is judged (domain/escalation.py): only a failure
or an SGV rejection escalates, within `--max-pairs`. The eligible pairs then run
again with the AI matcher, through the same pipeline (`georef-run` with an external run),
into `--out`; a `georef-verify` of `--out` judges them like any other candidate.
`escalation.json` in `--out` lists every pair of the classic run with its decision and
why: escalated, not_eligible, over_budget or unavailable (no ONNX Runtime, a refused
pack), and the AI's result for those that ran.

The AI run looks at the same windows and masks as the classic one: when the classic run
used `--search` or `--masks`, the same folders must be given (checked by SHA-256 against
its run.json), and never the other way round.

Exit 0: every eligible pair ran with the AI (or none was eligible); 3: some eligible pair
did not (over budget, AI unavailable, or a problem with that pair), the others went on;
1: unusable input (manifest, classic run, verdicts, profile, folders).
"""

import hashlib
import json
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import running, verifying
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.checking import load
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.masking import SUMMARY as MASKS
from dsgeorref_geo.contexts.geometric_quality.domain import corpus
from dsgeorref_geo.contexts.georeferencing.domain import homography

from ...domain import RecoveryError, RunnerSettings, parse_manifest
from ...domain.escalation import (
    CLASSIC,
    ESCALATION_SCHEMA_VERSION,
    Classic,
    Decision,
    checkpoint_of,
    pair_row,
    plan,
)
from ..modelpacks.loading import LoadedMatcher, PackRefused, load_matcher
from ..onnx.runtime import ModelUnreadable, RuntimeUnavailable

OK, PROBLEMS, UNUSABLE = 0, 3, 1
REPORT = "escalation.json"
Pack = tuple[Path, Path, Path]  # manifest, folder with the files, registry


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _same_sources(run: Mapping[str, Any], search: Path | None, masks: Path | None) -> None:
    """The AI looks at the same windows and masks as the classic run did, or not at all."""
    given = (
        None if search is None else _sha(search / "candidates.json"),
        None if masks is None else _sha(masks / MASKS),
    )
    if given != (run.get("search_sha256"), run.get("masks_sha256")):
        raise corpus.CorpusError(
            "use as mesmas --search e --masks da rodada clássica (conferidas pelo SHA-256)"
        )


def _checkpoint(pack: Pack) -> str:
    """The matcher that must have run before this pack's; a manifest that cannot be read
    is told later, as an unavailable matcher."""
    try:
        return checkpoint_of(parse_manifest(load(pack[0], "manifesto do pack")).matcher_id)
    except (ValueError, OSError):
        return CLASSIC


def _classic(
    manifest_path: Path, folder: Path, verdicts: Path, expected: str
) -> tuple[corpus.Manifest, dict[str, Any], list[Classic]]:
    manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
    run = load(folder / "run.json", "run.json da rodada clássica")
    if not isinstance(run, dict) or run.get("corpus_digest") != manifest.digest:
        raise corpus.CorpusError("a rodada clássica é de outro corpus (corpus_digest)")
    runner = run.get("runner", {})
    found = CLASSIC if runner.get("kind") == "classic" else runner.get("runner_id")
    if found != expected:
        raise corpus.CorpusError(
            f"--classic precisa ser uma rodada do casador {expected}, que vem antes deste; "
            f"esta é do {found}"
        )
    candidates: dict[str, dict[str, Any]] = {}
    for row in run["pairs"]:
        if "problem" not in row:
            candidates[row["pair_id"]] = load(folder / f"{row['pair_id']}.json", "candidato")
    bound, _summary, problems = verifying.read_verdicts(verdicts, run, candidates)
    unbound = {p.split(":")[0]: p for p in problems}
    pairs = []
    for row in run["pairs"]:
        verdict, failure_class = bound.get(row["pair_id"], (None, None))
        problem = row.get("problem") or unbound.get(row["pair_id"])
        pairs.append(
            Classic(
                row["pair_id"],
                row["kind"],
                row.get("status"),
                row.get("failure"),
                verdict,
                failure_class,
                problem,
            )
        )
    return manifest, run, pairs


def try_matcher(pack: Pack, settings: RunnerSettings) -> tuple[LoadedMatcher | None, str | None]:
    try:
        return load_matcher(*pack, settings), None
    except PackRefused as refused:
        return None, str(refused)
    except (RecoveryError, RuntimeUnavailable, ModelUnreadable, OSError, ValueError) as error:
        return None, str(error)


def _ai_rows(summary: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    keep = ("status", "failure", "correspondences", "residuals", "problem")
    return {r["pair_id"]: {k: r.get(k) for k in keep} for r in summary.get("pairs", [])}


def _rows(
    pairs: list[Classic],
    decisions: list[Decision],
    late: list[str],
    ai: Mapping[str, dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    rows = []
    for pair, decision in zip(pairs, decisions, strict=True):
        if not decision.eligible:
            outcome, result = "not_eligible", None
        elif pair.pair_id in late:
            outcome, result = "over_budget", None
        elif ai is None:
            outcome, result = "unavailable", None
        else:
            outcome, result = "escalated", ai.get(pair.pair_id)
        rows.append(pair_row(pair, decision, outcome, result))
    return rows


def _count(rows: list[dict[str, Any]]) -> dict[str, int]:
    count = {d: sum(r["decision"] == d for r in rows) for d in ("escalated", "not_eligible")}
    count |= {d: sum(r["decision"] == d for r in rows) for d in ("over_budget", "unavailable")}
    ran = [r["ai"] for r in rows if r["ai"] is not None]
    return count | {
        "eligible": sum(r["reason"] in ("classic_failed", "sgv_rejected") for r in rows),
        "ai_estimated": sum(a.get("status") == "estimated" for a in ran),
        "ai_failed": sum(a.get("status") == "failed" for a in ran),
        "ai_problems": sum(a.get("problem") is not None for a in ran),
    }


def _run_ai(
    manifest_path: Path,
    where: tuple[Path, Path, Path | None],  # matching profile, out, root
    env: Mapping[str, str],
    chosen: list[str],
    options: Mapping[str, Any],
    loaded: LoadedMatcher,
) -> dict[str, Any]:
    """The eligible pairs, again, through the same pipeline with the AI matcher."""
    settings = loaded.runner.settings
    external = running.ExternalRun(
        loaded.runner,
        loaded.use,
        loaded.license,
        {"max_keypoints": settings.max_keypoints, "threads": settings.threads},
    )
    profile, out, root = where
    summary, _code = running.run_file(
        manifest_path,
        profile,
        out,
        root,
        env,
        chosen,
        options.get("search"),
        options.get("masks"),
        external,
    )
    return summary


def _header(
    manifest: corpus.Manifest,
    run: Mapping[str, Any],
    folders: tuple[Path, Path],  # classic run, verdicts
    loaded: LoadedMatcher | None,
    budget: dict[str, int],
    checkpoint: str,
) -> dict[str, Any]:
    classic, verdicts = folders
    return {
        "schema_version": ESCALATION_SCHEMA_VERSION,
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "checkpoint": checkpoint,
        "classic": {
            "run_profile": run.get("profile"),
            "run_sha256": _sha(classic / "run.json"),
            "verify_sha256": _sha(verdicts / verifying.SUMMARY),
        },
        "capability": None if loaded is None else loaded.use.capability,
        "matcher": None if loaded is None else homography.matcher_use_document(loaded.use),
        "budget": budget,
    }


def escalate_file(
    manifest_path: Path,
    sources: tuple[Path, Path, Path, Path],  # classic run, verdicts, matching profile, out
    pack: Pack,
    root: Path | None,
    env: Mapping[str, str],
    options: Mapping[str, Any],  # max_pairs, keypoints, threads, search, masks
) -> tuple[dict[str, Any], int]:
    classic, verdicts, profile, out = sources
    started = time.monotonic()
    try:
        settings = RunnerSettings(options["keypoints"], options["threads"])
        checkpoint = _checkpoint(pack)
        manifest, run, pairs = _classic(manifest_path, classic, verdicts, checkpoint)
        _same_sources(run, options.get("search"), options.get("masks"))
        if out.resolve() in (classic.resolve(), verdicts.resolve()) or (out / REPORT).exists():
            raise corpus.CorpusError("--out deve ser uma pasta nova, sem escalonamento anterior")
        decisions, chosen, late = plan(pairs, options["max_pairs"], checkpoint)
        homography.parse_profile(load(profile, "perfil de casamento"))
        out.mkdir(parents=True, exist_ok=True)
    except (ValueError, KeyError, TypeError, OSError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    loaded, why = try_matcher(pack, settings) if chosen else (None, None)
    ai: dict[str, dict[str, Any]] | None = {} if not chosen else None
    if loaded is not None:
        summary = _run_ai(manifest_path, (profile, out, root), env, chosen, options, loaded)
        if not summary.get("pairs") and summary.get("problems"):  # the run itself refused
            return {"ok": False, "problems": list(summary["problems"])}, UNUSABLE
        ai = _ai_rows(summary)
    rows = _rows(pairs, decisions, late, ai)
    count = _count(rows)
    budget = {"max_pairs": options["max_pairs"], "max_keypoints": settings.max_keypoints}
    budget |= {"threads": settings.threads}
    report = _header(manifest, run, (classic, verdicts), loaded, budget, checkpoint)
    report |= {
        "ok": count["over_budget"] + count["unavailable"] + count["ai_problems"] == 0,
        "available": loaded is not None or not chosen,
        "unavailable_reason": why,
        "pairs": rows,
        **count,
        "seconds": round(time.monotonic() - started, 1),
    }
    (out / REPORT).write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", "utf-8")
    return report, OK if report["ok"] else PROBLEMS
