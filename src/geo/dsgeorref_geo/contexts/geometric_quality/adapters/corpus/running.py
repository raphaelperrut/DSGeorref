"""Run the BC-006 classical pipeline over the pairs of a corpus (EPIC-023 Lote 4).

`dsgeorref ops georef-run MANIFEST --profile FILE --out DIR [--root DIR] [--pair ID ...]
[--search DIR]` reads a valid corpus manifest and a matching profile, checks the SHA-256
of every file a pair needs (once per file), runs `georeference_pair` and writes one
homography-candidate document per pair to `--out`, plus `run.json`, the printed summary.

Exit 0: every selected pair produced a candidate (estimated or a coded failure, which is
a result, not an error); 3: some pair could not run (missing or changed file, unreadable
image, no window, no GSD); 1: unusable manifest, profile, root or output folder.
BC-007 only consumes BC-006 through its published entry point and contract.

With `--search DIR` (EPIC-022 Lote 3), the window of each pair is no longer the manifest's
`reference_window` but the first window the probable search ranked for that target on
that reference (the folder `ops georef-search` wrote, bound to the same corpus digest);
each row says where its window came from. A target the search refused, or left without a
window on that reference, is a problem, never a silent fallback to the manifest window.

With `--masks DIR` (EPIC-045 Lote 2), the folder `ops georef-masks` wrote for the same
corpus, the features of each target come only from the terrain of its analysis mask, not
from the profile's fixed border band; each row names the mask by SHA-256. A target
without a mask there, or whose mask is not its photo's, is a problem for that pair alone,
never a silent fallback to the border band. A mask the operator corrected (Lote 3) also
names its parent version and the SHA-256 of every correction.

With a matching profile 1.1.0 that has a pyramid (EPIC-047), every candidate is refined
coarse to fine (candidate 1.2.0), the runner's `pyramid` step names the parameters and
each row lists its levels (GSD and status).

With an external run (EPIC-050 Lote 3, `ops georef-escalate` of BC-009), an AI matcher
finds the correspondences of the pairs asked for: every candidate names it (schema
1.3.0) and run.json's runner is a model runner (pack id, version, digest and licence;
the runtime among the libraries), so georef-verify, georef-evaluate and georef-provenance
read the folder as any other run.

With a matching profile 1.3.0 that has `gcp_selection` (EPIC-052 Lote 2, REQ-GCP-001),
each estimated candidate gets `<pair>.gcps.json` next to it (gcp-selection 1.0.0, naming
the candidate file by SHA-256): the final GCPs and every other correspondence with the
reason it was left out; the row summarises it. The homography is never changed by it.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.adapters import pipeline
from dsgeorref_geo.contexts.georeferencing.adapters.masking.reading import mask_reference
from dsgeorref_geo.contexts.georeferencing.adapters.vision.correspondences import ExternalMatcher
from dsgeorref_geo.contexts.georeferencing.domain import homography
from dsgeorref_geo.contexts.georeferencing.domain.gcps import GcpSelection, gcp_selection_document
from dsgeorref_geo.contexts.reference_discovery.domain import search as rd

from ...domain import corpus
from ...domain.corpus.records import Asset, Manifest, Pair
from .checking import Checked, corpus_root, load, selected, told
from .filesystem import LocalCorpusFiles, OutsideRoot
from .masking import SUMMARY, masks_of

OK, PROBLEMS, UNUSABLE = 0, 3, 1


Windows = Mapping[str, list[rd.Candidate]]  # target id -> ranked windows from the search
Masks = Mapping[str, Mapping[str, Any]]  # target id -> its row of masks.json, and folder


@dataclass(frozen=True)
class ExternalRun:
    """An AI matcher in place of RootSIFT, as BC-009 built it (EPIC-050 Lote 3)."""

    matcher: ExternalMatcher
    use: homography.MatcherUse
    license: str  # SPDX of the pack
    params: Mapping[str, Any]  # the runner's budget, as it ran (keypoints, threads)


def _window(
    pair: Pair, windows: Windows | None
) -> tuple[tuple[str, float, float, float, float], dict[str, Any]]:
    if windows is None:
        if pair.window is None:
            raise corpus.CorpusError("par sem reference_window")
        return pair.window, {"source": "manifest"}
    for found in windows.get(pair.target_asset_id, []):
        if found.reference_asset_id == pair.reference_asset_id:
            origin = {
                "source": "search",
                "rank": found.rank,
                "origin": found.source,
                "score": found.score,
            }
            return (found.crs, *found.bounds), origin
    raise corpus.CorpusError("a busca não deu janela para este alvo nesta referência")


def _mask(pair: Pair, masks: Masks | None) -> tuple[Path | None, dict[str, Any] | None]:
    """The folder of the target's mask and what the row says of it; none without --masks."""
    if masks is None:
        return None, None
    entry = masks.get(pair.target_asset_id)
    if entry is None:
        raise corpus.CorpusError("alvo sem máscara analítica na pasta de --masks")
    found = mask_reference(entry["folder"])
    if found["sha256"] != entry["sha256"]:
        raise corpus.CorpusError("máscara diferente da registrada em masks.json")
    used = {"sha256": entry["sha256"], "terrain": entry["areas"]["terrain"]}
    if corrections := [c["sha256"] for c in found["document"]["corrections"]]:
        used.update(parent_sha256=found["document"]["parent_sha256"], corrections=corrections)
    return entry["folder"], used


def _pair_input(
    pair: Pair,
    assets: Mapping[str, Asset],
    root: Path,
    window: tuple[str, float, float, float, float],
    origin: Mapping[str, Any],
    mask: Path | None = None,
) -> pipeline.PairInput:
    target, reference = assets[pair.target_asset_id], assets[pair.reference_asset_id]
    if target.gsd_m is None:
        raise corpus.CorpusError("alvo sem gsd_m")
    crs, xmin, ymin, xmax, ymax = window
    return pipeline.PairInput(
        candidate_id=pair.pair_id,
        target_path=root / target.path,
        target_sha256=target.sha256,
        target_gsd_m=target.gsd_m,
        reference_path=root / reference.path,
        reference_sha256=reference.sha256,
        frame=homography.MapFrame(crs),
        window=(xmin, ymin, xmax, ymax),
        window_origin=homography.WindowOrigin(
            origin["source"], origin.get("rank"), origin.get("origin"), origin.get("score")
        ),
        mask=mask,
        turn_deg=pair.turn_deg,
    )


def _run_pair(
    pair: Pair,
    manifest: Manifest,
    root: Path,
    checked: Checked,
    profile: homography.MatchingProfile,
    out: Path,
    windows: Windows | None = None,
    masks: Masks | None = None,
    external: ExternalRun | None = None,
) -> dict[str, Any]:
    assets = {a.asset_id: a for a in manifest.assets}
    row: dict[str, Any] = {"pair_id": pair.pair_id, "kind": pair.kind, "started_at": _now()}
    try:
        window, row["window"] = _window(pair, windows)
        mask, used = _mask(pair, masks)
        if used is not None:
            row["mask"] = used
        if not (
            checked.ok(assets[pair.target_asset_id]) and checked.ok(assets[pair.reference_asset_id])
        ):
            return {**row, "problem": "arquivo ausente ou com SHA-256 diferente do manifesto"}
        found = None if external is None else (external.matcher, external.use)
        candidate, gcps = pipeline.georeference_with_gcps(
            _pair_input(pair, assets, root, window, row["window"], mask), profile, found
        )
    except (corpus.CorpusError, homography.GeoreferencingError, OSError) as error:
        return {**row, "problem": str(error) or type(error).__name__}
    document = homography.candidate_document(candidate)
    path = out / f"{pair.pair_id}.json"
    path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    if gcps is not None:  # EPIC-052: the final GCPs, next to the candidate they name
        row["gcps"] = _gcps(gcps, pair.pair_id, _file_sha(path), out)
    failure = document["failure"]
    row.update(
        ended_at=_now(),
        status=document["status"],
        failure=None if failure is None else failure["code"],
        correspondences=document["correspondences"],
        residuals=document["residuals"],
    )
    if document.get("levels"):  # EPIC-047: the pyramid each candidate went through
        row["levels"] = [
            {"gsd_m": lv["gsd_m"], "status": lv["status"]} for lv in document["levels"]
        ]
    return row


def _gcps(selection: GcpSelection, pair_id: str, candidate_sha: str, out: Path) -> dict[str, Any]:
    document = gcp_selection_document(selection, pair_id, candidate_sha)
    (out / f"{pair_id}.gcps.json").write_text(
        json.dumps(document, indent=1) + "\n", encoding="utf-8"
    )
    summary = document["summary"]
    keys = ("used", "coverage", "condition_number", "well_conditioned")
    return {k: summary[k] for k in keys}


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _windows(folder: Path, manifest: Manifest) -> Windows:
    summary = load(folder / "search.json", "resumo da busca")
    if not isinstance(summary, dict) or summary.get("corpus_digest") != manifest.digest:
        raise corpus.CorpusError("a busca é de outro corpus (corpus_digest)")
    found = rd.parse_candidate_set(load(folder / "candidates.json", "candidatos da busca"))
    return {t.target_id: list(t.candidates) for t in found.targets}


def _runner(
    profile: homography.MatchingProfile, masked: bool, external: ExternalRun | None
) -> dict[str, Any]:
    """The runner manifest (REQ-AI-005): classic, or the AI model that took its place."""
    libraries = pipeline.libraries() | pipeline.program()
    runner = homography.classic_runner(profile, None, libraries, masked=masked)
    if external is None:
        return runner
    use = external.use
    model = {"name": use.pack_id, "version": use.pack_version, "sha256": use.pack_sha256}
    runner.update(
        runner_id=use.matcher_id,
        runner_version=use.matcher_version,
        kind="model",
        model={**model, "license": external.license},
    )
    params = {"capability": use.capability, "pack_sha256": use.pack_sha256, **external.params}
    runner["preprocessing"].append({"step": "matcher", "params": params})
    runner["libraries"][use.runtime] = use.runtime_version
    if use.runtime_version.endswith("+cuda"):  # as the runtime itself says (BC-009)
        runner["device"] = {"kind": "cuda", "name": None}
    return runner


def _summary(
    manifest: Manifest,
    profile: homography.MatchingProfile,
    rows: list[dict[str, Any]],
    sources: tuple[Path | None, Path | None],
    external: ExternalRun | None = None,
) -> dict[str, Any]:
    """run.json: the rows and what the run looked with (`sources`: --search, --masks)."""
    search, masks = sources
    problems = sum("problem" in r for r in rows)
    return {
        "ok": not problems,
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "profile": {
            "profile_id": profile.profile_id,
            "profile_version": profile.profile_version,
            "sha256": profile.sha256,
        },
        "window_source": "manifest" if search is None else "search",
        "search_sha256": None if search is None else _file_sha(search / "candidates.json"),
        "target_mask": "border_band" if masks is None else "analysis_mask",
        "masks_sha256": None if masks is None else _file_sha(masks / SUMMARY),
        "runner": _runner(profile, masks is not None, external),
        "pairs": rows,
        "estimated": sum(r.get("status") == "estimated" for r in rows),
        "failed": sum(r.get("status") == "failed" for r in rows),
        "problems": problems,
    }


def run_file(
    manifest_path: Path,
    profile_path: Path,
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
    pairs: Iterable[str] = (),
    search: Path | None = None,
    masks: Path | None = None,
    external: ExternalRun | None = None,
) -> tuple[dict[str, Any], int]:
    try:
        document = load(manifest_path, "manifesto")
        manifest = corpus.validate(corpus.parse(document))
        profile = homography.parse_profile(load(profile_path, "perfil"))
        chosen = selected(manifest, pairs)
        windows = None if search is None else _windows(search, manifest)
        found = None if masks is None else masks_of(masks, manifest)
    except (corpus.CorpusError, homography.GeoreferencingError, rd.SearchError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    base = corpus_root(manifest, root, env)
    if base is None:
        problem = f"raiz do corpus indisponível: use --root ou {manifest.root_env}"
        return {"ok": False, "problems": [problem]}, UNUSABLE
    try:
        out.mkdir(parents=True, exist_ok=True)
        checked = Checked(LocalCorpusFiles(base))
        rows = [
            _run_pair(p, manifest, base.resolve(), checked, profile, out, windows, found, external)
            for p in told("casamento", chosen)
        ]
    except OutsideRoot as error:
        return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE
    except OSError as error:
        return {"ok": False, "problems": [f"pasta de saída inutilizável: {error}"]}, UNUSABLE
    summary = _summary(manifest, profile, rows, (search, masks), external)
    problems = summary["problems"]
    (out / "run.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return summary, OK if not problems else PROBLEMS
