"""Run the BC-006 classical pipeline over the pairs of a corpus (EPIC-023 Lote 4).

`dsgeorref ops georef-run MANIFEST --profile FILE --out DIR [--root DIR] [--pair ID ...]`
reads a valid corpus manifest and a matching profile, checks the SHA-256 of every file a
pair needs (once per file), runs `georeference_pair` and writes one homography-candidate
document per pair to `--out`, plus `run.json`, the summary that is also printed.

Exit 0: every selected pair produced a candidate (estimated or a coded failure, which is
a result, not an error); 3: some pair could not run (missing or changed file, unreadable
image, no window, no GSD); 1: unusable manifest, profile, root or output folder.
BC-007 only consumes BC-006 through its published entry point and contract.
"""

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.adapters import pipeline
from dsgeorref_geo.contexts.georeferencing.domain import homography

from ...domain import corpus
from ...domain.corpus.records import Asset, Manifest, Pair
from .filesystem import LocalCorpusFiles, OutsideRoot

OK, PROBLEMS, UNUSABLE = 0, 3, 1


def _load(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise corpus.CorpusError(f"{what} ilegível: {path.name}") from error


class _Checked:
    """SHA-256 of each corpus file, computed once (the reference can be gigabytes)."""

    def __init__(self, files: LocalCorpusFiles) -> None:
        self.files, self.seen = files, dict[str, bool]()

    def ok(self, asset: Asset) -> bool:
        if asset.path not in self.seen:
            size = self.files.size(asset.path)
            same = size == asset.bytes and self.files.sha256(asset.path) == asset.sha256
            self.seen[asset.path] = same
        return self.seen[asset.path]


def _pair_input(pair: Pair, assets: Mapping[str, Asset], root: Path) -> pipeline.PairInput:
    target, reference = assets[pair.target_asset_id], assets[pair.reference_asset_id]
    if pair.window is None:
        raise corpus.CorpusError("par sem reference_window")
    if target.gsd_m is None:
        raise corpus.CorpusError("alvo sem gsd_m")
    crs, xmin, ymin, xmax, ymax = pair.window
    return pipeline.PairInput(
        candidate_id=pair.pair_id,
        target_path=root / target.path,
        target_sha256=target.sha256,
        target_gsd_m=target.gsd_m,
        reference_path=root / reference.path,
        reference_sha256=reference.sha256,
        frame=homography.MapFrame(crs),
        window=(xmin, ymin, xmax, ymax),
    )


def _run_pair(
    pair: Pair,
    manifest: Manifest,
    root: Path,
    checked: _Checked,
    profile: homography.MatchingProfile,
    out: Path,
) -> dict[str, Any]:
    assets = {a.asset_id: a for a in manifest.assets}
    row: dict[str, Any] = {"pair_id": pair.pair_id, "kind": pair.kind}
    try:
        if not (
            checked.ok(assets[pair.target_asset_id]) and checked.ok(assets[pair.reference_asset_id])
        ):
            return {**row, "problem": "arquivo ausente ou com SHA-256 diferente do manifesto"}
        candidate = pipeline.georeference_pair(_pair_input(pair, assets, root), profile)
    except (corpus.CorpusError, homography.GeoreferencingError, OSError) as error:
        return {**row, "problem": str(error) or type(error).__name__}
    document = homography.candidate_document(candidate)
    (out / f"{pair.pair_id}.json").write_text(
        json.dumps(document, indent=1) + "\n", encoding="utf-8"
    )
    failure = document["failure"]
    return {
        **row,
        "status": document["status"],
        "failure": None if failure is None else failure["code"],
        "correspondences": document["correspondences"],
        "residuals": document["residuals"],
    }


def _selected(manifest: Manifest, wanted: Iterable[str]) -> list[Pair]:
    wanted = list(wanted)
    known = {p.pair_id for p in manifest.pairs}
    if unknown := sorted(set(wanted) - known):
        raise corpus.CorpusError(f"par inexistente no corpus: {', '.join(unknown)}")
    return [p for p in manifest.pairs if not wanted or p.pair_id in wanted]


def run_file(
    manifest_path: Path,
    profile_path: Path,
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
    pairs: Iterable[str] = (),
) -> tuple[dict[str, Any], int]:
    try:
        document = _load(manifest_path, "manifesto")
        manifest = corpus.validate(corpus.parse(document))
        profile = homography.parse_profile(_load(profile_path, "perfil"))
        selected = _selected(manifest, pairs)
    except (corpus.CorpusError, homography.GeoreferencingError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    variable = manifest.root_env
    base = root or (Path(env[variable]) if env.get(variable) else None)
    if base is None or not base.is_dir():
        return {
            "ok": False,
            "problems": [f"raiz do corpus indisponível: use --root ou {variable}"],
        }, UNUSABLE
    try:
        out.mkdir(parents=True, exist_ok=True)
        checked = _Checked(LocalCorpusFiles(base))
        rows = [_run_pair(p, manifest, base.resolve(), checked, profile, out) for p in selected]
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
        "pairs": rows,
        "estimated": sum(r.get("status") == "estimated" for r in rows),
        "failed": sum(r.get("status") == "failed" for r in rows),
        "problems": len(problems),
    }
    (out / "run.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return summary, OK if not problems else PROBLEMS
