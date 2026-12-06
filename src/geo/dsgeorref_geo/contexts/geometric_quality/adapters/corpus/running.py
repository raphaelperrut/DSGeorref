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
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.adapters import pipeline
from dsgeorref_geo.contexts.georeferencing.domain import homography
from dsgeorref_geo.contexts.reference_discovery.domain import search as rd

from ...domain import corpus
from ...domain.corpus.records import Asset, Manifest, Pair
from .checking import Checked, corpus_root, load
from .filesystem import LocalCorpusFiles, OutsideRoot

OK, PROBLEMS, UNUSABLE = 0, 3, 1


Windows = Mapping[str, list[rd.Candidate]]  # target id -> ranked windows from the search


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


def _pair_input(
    pair: Pair,
    assets: Mapping[str, Asset],
    root: Path,
    window: tuple[str, float, float, float, float],
    origin: Mapping[str, Any],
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
    )


def _run_pair(
    pair: Pair,
    manifest: Manifest,
    root: Path,
    checked: Checked,
    profile: homography.MatchingProfile,
    out: Path,
    windows: Windows | None = None,
) -> dict[str, Any]:
    assets = {a.asset_id: a for a in manifest.assets}
    row: dict[str, Any] = {"pair_id": pair.pair_id, "kind": pair.kind, "started_at": _now()}
    try:
        window, row["window"] = _window(pair, windows)
        if not (
            checked.ok(assets[pair.target_asset_id]) and checked.ok(assets[pair.reference_asset_id])
        ):
            return {**row, "problem": "arquivo ausente ou com SHA-256 diferente do manifesto"}
        candidate = pipeline.georeference_pair(
            _pair_input(pair, assets, root, window, row["window"]), profile
        )
    except (corpus.CorpusError, homography.GeoreferencingError, OSError) as error:
        return {**row, "problem": str(error) or type(error).__name__}
    document = homography.candidate_document(candidate)
    (out / f"{pair.pair_id}.json").write_text(
        json.dumps(document, indent=1) + "\n", encoding="utf-8"
    )
    failure = document["failure"]
    return {
        **row,
        "ended_at": _now(),
        "status": document["status"],
        "failure": None if failure is None else failure["code"],
        "correspondences": document["correspondences"],
        "residuals": document["residuals"],
    }


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _selected(manifest: Manifest, wanted: Iterable[str]) -> list[Pair]:
    wanted = list(wanted)
    known = {p.pair_id for p in manifest.pairs}
    if unknown := sorted(set(wanted) - known):
        raise corpus.CorpusError(f"par inexistente no corpus: {', '.join(unknown)}")
    return [p for p in manifest.pairs if not wanted or p.pair_id in wanted]


def _windows(folder: Path, manifest: Manifest) -> Windows:
    summary = load(folder / "search.json", "resumo da busca")
    if not isinstance(summary, dict) or summary.get("corpus_digest") != manifest.digest:
        raise corpus.CorpusError("a busca é de outro corpus (corpus_digest)")
    found = rd.parse_candidate_set(load(folder / "candidates.json", "candidatos da busca"))
    return {t.target_id: list(t.candidates) for t in found.targets}


def run_file(
    manifest_path: Path,
    profile_path: Path,
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
    pairs: Iterable[str] = (),
    search: Path | None = None,
) -> tuple[dict[str, Any], int]:
    try:
        document = load(manifest_path, "manifesto")
        manifest = corpus.validate(corpus.parse(document))
        profile = homography.parse_profile(load(profile_path, "perfil"))
        selected = _selected(manifest, pairs)
        windows = None if search is None else _windows(search, manifest)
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
            _run_pair(p, manifest, base.resolve(), checked, profile, out, windows) for p in selected
        ]
    except OutsideRoot as error:
        return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE
    except OSError as error:
        return {"ok": False, "problems": [f"pasta de saída inutilizável: {error}"]}, UNUSABLE
    problems = [r for r in rows if "problem" in r]
    summary = {
        "ok": not problems,
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "profile": {
            "profile_id": profile.profile_id,
            "profile_version": profile.profile_version,
            "sha256": profile.sha256,
        },
        "window_source": "manifest" if windows is None else "search",
        "search_sha256": None if search is None else _file_sha(search / "candidates.json"),
        "runner": homography.classic_runner(profile, None, pipeline.libraries()),
        "pairs": rows,
        "estimated": sum(r.get("status") == "estimated" for r in rows),
        "failed": sum(r.get("status") == "failed" for r in rows),
        "problems": len(problems),
    }
    (out / "run.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return summary, OK if not problems else PROBLEMS
