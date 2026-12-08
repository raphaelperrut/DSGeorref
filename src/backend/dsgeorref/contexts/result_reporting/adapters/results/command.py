"""`dsgeorref ops georef-results MANIFEST --candidates DIR --verdicts DIR --provenance DIR
--out DIR [--root DIR]` (EPIC-030 Lote 3, REQ-EPIC-037).

One ImageResult 1.0.0 per image of a georeferencing run, success or failure, exported to
`OUT/results.json` (image-results 1.0.0) and `OUT/results.csv`:
- the images are the targets of the positive pairs the run took; negative pairs are
  benchmark controls, not images of the lot, and are only counted;
- each image file is checked under the corpus root (--root, or the variable the manifest
  names): missing or changed since registered is `failed` with `input.unavailable`;
- otherwise the candidate, the verdict and the provenance of its pair, bound together,
  decide the status, the diagnostic and the lineage.
An image whose result cannot be built (a run problem the taxonomy has no code for, a
missing or inconsistent document of its attempt) is told apart, with its problem, and
never holds back the rest of the lot: the export is written all the same.
Exit 0 every image reported; 3 written, but some image is apart (`unreported`);
1 unusable input (nothing written).
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...domain import results as rs
from ...domain.taxonomy import Taxonomy
from ..taxonomy.loading import official_taxonomy
from .reading import (
    FILE_PROBLEM,
    Run,
    Unusable,
    attempt_documents,
    corpus_root,
    open_run,
    render_lineage,
    unavailable_detail,
)

OK, PROBLEMS, UNUSABLE = 0, 3, 1


def _image_of(run: Run, pair_id: str) -> rs.Image:
    pair = next((p for p in run.manifest["pairs"] if p.get("pair_id") == pair_id), None)
    if pair is None:
        raise Unusable(f"par fora do manifesto: {pair_id}")
    asset = next(a for a in run.manifest["assets"] if a.get("asset_id") == pair["target_asset_id"])
    return rs.image(str(asset["asset_id"]), str(asset["path"]), str(asset["sha256"]))


def _result(
    taxonomy: Taxonomy, run: Run, row: Mapping[str, Any], places: tuple[Path, ...]
) -> dict[str, Any]:
    """`places`: the corpus root, then the candidates, verdicts and provenance folders,
    and, when given, the renders folder (EPIC-044)."""
    pair_id = str(row["pair_id"])
    image = _image_of(run, pair_id)
    detail = unavailable_detail(places[0], image.relative_path, image.sha256)
    if detail is None and row.get("problem") == FILE_PROBLEM:
        detail = f"{FILE_PROBLEM} na rodada: {image.relative_path}"
    if detail is not None:
        missing = rs.unavailable(taxonomy, detail)
        return rs.result(image, "failed", pair_id, missing, rs.NO_LINEAGE)
    if "problem" in row:
        raise rs.ResultError(f"problema da rodada sem código na taxonomia: {row['problem']}")
    folders = (places[1], places[2], places[3])
    window = str(run.run.get("window_source"))
    candidate, verdict, record = attempt_documents(folders, window, pair_id, image.sha256)
    status, diagnostic = rs.outcome(taxonomy, candidate, verdict)
    rendered = None
    if status == "accepted" and len(places) > 4:
        rendered = render_lineage(places[4], pair_id, image.sha256, folders[0])
    lineage = {
        "candidate_sha256": verdict["candidate_sha256"],
        "provenance_sha256": record.sha256,
        "render_provenance_sha256": rendered,
    }
    return rs.result(image, status, pair_id, diagnostic, lineage)


def _report(
    taxonomy: Taxonomy, run: Run, positives: list[Mapping[str, Any]], places: tuple[Path, ...]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every image of the lot, reported or told apart; one never holds back another."""
    reported, apart = [], []
    for row in positives:
        pair_id = str(row["pair_id"])
        image = _image_of(run, pair_id)
        try:
            reported.append(_result(taxonomy, run, row, places))
        except Unusable:
            raise
        except (ValueError, KeyError, TypeError) as error:  # ResultError, TaxonomyError
            apart.append(rs.unreported(image.document(), pair_id, str(error) or repr(error)))
    return reported, apart


def _execution(run: Run) -> dict[str, Any]:
    return {
        "corpus_id": run.manifest.get("corpus_id"),
        "corpus_digest": run.digest,
        "window_source": run.run.get("window_source"),
        "matching_profile": run.run.get("profile"),
        "sgv_profile": run.verify.get("sgv_profile"),
    }


def _write(out: Path, document: Mapping[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
    (out / "results.json").write_text(text, encoding="utf-8")
    (out / "results.csv").write_text(rs.export_csv(document), encoding="utf-8")


def results_file(
    manifest: Path,
    folders: tuple[Path, Path, Path],
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
    renders: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """`folders`: the candidates (georef-run), verdicts (georef-verify) and provenance
    (the provenance/ folder georef-provenance wrote); `renders`, the folder of
    georef-render (EPIC-044 Lote 3), whose provenance goes into the lineage of each
    accepted image it rendered."""
    taxonomy = official_taxonomy()
    try:
        run = open_run(manifest, folders[0], folders[1])
        extra = () if renders is None else (renders,)
        places: tuple[Path, ...] = (corpus_root(run.manifest, root, env), *folders, *extra)
        rows = [r for r in run.run.get("pairs", []) if isinstance(r, Mapping)]
        positives = [r for r in rows if r.get("kind") == "positive"]
        reported, apart = _report(taxonomy, run, positives, places)
        document = rs.export_document(taxonomy.version, _execution(run), reported, apart)
    except (Unusable, KeyError, TypeError, StopIteration, rs.ResultError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    try:
        _write(out, document)
    except OSError as error:
        return {"ok": False, "problems": [f"pasta de saída inutilizável: {error}"]}, UNUSABLE
    problems = [f"{u['attempt']}: {u['problem']}" for u in document["unreported"]]
    return {
        "ok": not problems,
        "summary": document["summary"],
        "problems": problems,
        "controls_not_reported": len(rows) - len(positives),
        "json": str(out / "results.json"),
        "csv": str(out / "results.csv"),
    }, PROBLEMS if problems else OK
