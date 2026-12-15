"""`dsgeorref ops georef-evaluate MANIFEST --candidates DIR [--root DIR] [--verdicts DIR
[--result FILE --split NAME]] [--project FILE [--poses DIR]]` (EPIC-023 Lote 5, EPIC-024
Lote 4, EPIC-111 Lote 5).

Reads the folder `ops georef-run` wrote (its run.json says which pairs ran), checks each
candidate against its contract and against the manifest (same pair, same target and
reference SHA-256), reads the ground truth of the positive pairs with its SHA-256
checked, and prints the evaluation report (domain/corpus/evaluation.py).
Exit 0: report complete; 3: some pair has no usable candidate or ground truth; 1:
unusable manifest, candidate folder or root.

With `--verdicts DIR` (the folder `ops georef-verify` wrote for this very run), every row
carries the SGV verdict, each verdict checked against the SHA-256 of its candidate; with
`--result FILE --split NAME` too, the benchmark-result of that split is written for
`ops corpus-gate` (domain/corpus/benchmark.py), only when the report is complete.

With `--project FILE [--poses DIR]` (EPIC-111 Lote 5), the camera of `ops camera-fit` is
measured on the same ground truth and the rule of the project names each pair's product
(ortho_evaluating.py). A project that cannot be opened makes the input unusable.
With `--graph DIR` (EPIC-053 Lote 4, needs --verdicts), what the reference graph made of each
photo and the error of the recovered ones (graph_evaluating.py); with `--project` too
(EPIC-055 Lote 5), the recovered photos' product from their attempts' camera poses.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.adapters.camera.choosing import ProductChooser

from ...domain import corpus
from ...domain.corpus.benchmark import benchmark_result, candidate_identity
from ...domain.corpus.evaluation import Decision, evaluate
from ...domain.corpus.gcp import GcpFile, gcp_violations, parse_gcp_set
from ...domain.corpus.records import Manifest
from .checking import candidate_document, corpus_root
from .filesystem import LocalCorpusFiles, OutsideRoot
from .graph_evaluating import add_graph
from .ortho_evaluating import add_ortho
from .verifying import read_verdicts

OK, PROBLEMS, UNUSABLE = 0, 3, 1


def _gcp(files: LocalCorpusFiles, manifest: Manifest, gcp_set_id: str) -> GcpFile:
    entry = next(g for g in manifest.gcp_sets if g.gcp_set_id == gcp_set_id)
    if files.size(entry.path) is None or files.sha256(entry.path) != entry.sha256:
        raise corpus.CorpusError("gabarito ausente ou com SHA-256 diferente do manifesto")
    gcp = parse_gcp_set(files.read_json(entry.path))
    if problems := gcp_violations(gcp):
        raise corpus.CorpusError(problems[0])
    return gcp


def _inputs(
    manifest: Manifest, folder: Path, files: LocalCorpusFiles, ran: list[str]
) -> tuple[dict[str, dict[str, Any]], dict[str, GcpFile], list[str]]:
    sha = {a.asset_id: a.sha256 for a in manifest.assets}
    candidates, gcps, problems = {}, {}, []
    for pair in (p for p in manifest.pairs if p.pair_id in ran):
        try:
            expected = (sha[pair.target_asset_id], sha[pair.reference_asset_id])
            candidates[pair.pair_id] = candidate_document(folder, pair.pair_id, expected)
            if pair.gcp_set_id:
                gcps[pair.gcp_set_id] = _gcp(files, manifest, pair.gcp_set_id)
        except (OSError, ValueError) as error:  # CorpusError and GeoreferencingError too
            problems.append(f"{pair.pair_id}: {error}")
    return candidates, gcps, problems


def _decisions(
    verdicts: Path | None, run: Mapping[str, Any], candidates: Mapping[str, Mapping[str, Any]]
) -> tuple[dict[str, Decision] | None, dict[str, Any] | None, list[str]]:
    if verdicts is None:
        return None, None, []
    return read_verdicts(verdicts, run, candidates)


def _result(
    manifest: Manifest,
    report: dict[str, Any],
    summary: Mapping[str, Any],
    run: Mapping[str, Any],
    target: tuple[Path, str],
) -> str | None:
    """Writes the benchmark-result; the problem when it cannot."""
    try:
        identity = candidate_identity(
            run["profile"], summary["sgv_profile"], summary["verifier_version"]
        )
        document = benchmark_result(manifest, report["pairs"], target[1], identity)
        target[0].write_text(
            json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        return str(error)
    return None


def _open(
    manifest_path: Path, folder: Path, result_without_verdicts: bool
) -> tuple[Manifest, dict[str, Any], list[str]]:
    manifest = corpus.validate(corpus.parse(json.loads(manifest_path.read_text(encoding="utf-8"))))
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    if run.get("corpus_digest") != manifest.digest:
        raise corpus.CorpusError("os candidatos são de outro corpus (corpus_digest)")
    if result_without_verdicts:
        raise corpus.CorpusError("--result exige --verdicts")
    return manifest, run, [str(r["pair_id"]) for r in run["pairs"]]


def _written(
    manifest: Manifest,
    report: dict[str, Any],
    summary: Mapping[str, Any],
    run: Mapping[str, Any],
    result: tuple[Path, str],
    problems: list[str],
) -> list[str]:
    """The benchmark-result goes out only from a complete report."""
    why = "relatório incompleto" if problems else _result(manifest, report, summary, run, result)
    return [f"benchmark-result não gravado: {why}"] if why else []


def _graph_needs(graph: Path | None, verdicts: Path | None) -> None:
    if graph is not None and verdicts is None:
        raise corpus.CorpusError("--graph exige --verdicts")


def _graph(
    report: dict[str, Any],
    manifest: Manifest,
    gcps: Any,
    folders: tuple[Path, Path | None, Path | None],
    chooser: ProductChooser | None = None,
) -> list[str] | str:
    """EPIC-053 Lote 4: the graph's problems (none without --graph), or why it cannot be
    read."""
    candidates, verdicts, graph = folders
    if graph is None or verdicts is None:
        return []
    try:
        return add_graph(report, manifest, gcps, (candidates, verdicts, graph), chooser)
    except (OSError, ValueError) as error:
        return f"grafo inutilizável: {error}"


def evaluate_file(
    manifest_path: Path,
    folder: Path,
    root: Path | None,
    env: Mapping[str, str],
    verdicts: Path | None = None,
    result: tuple[Path, str] | None = None,
    camera: tuple[Path | None, ...] = (None, None),
) -> tuple[dict[str, Any], int]:
    """`camera`: the georef project and the folder of the poses (EPIC-111 Lote 5) and,
    third, the folder of a reference graph (EPIC-053 Lote 4), which needs `verdicts`."""
    graph = (*camera, None)[2]
    try:
        _graph_needs(graph, verdicts)
        manifest, run, ran = _open(manifest_path, folder, result is not None and verdicts is None)
        chooser = None if camera[0] is None else ProductChooser(camera[0])
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    base = corpus_root(manifest, root, env)
    if base is None:
        problem = f"raiz do corpus indisponível: use --root ou {manifest.root_env}"
        return {"ok": False, "problems": [problem]}, UNUSABLE
    try:
        candidates, gcps, problems = _inputs(manifest, folder, LocalCorpusFiles(base), ran)
        decisions, summary, unread = _decisions(verdicts, run, candidates)
    except OutsideRoot as error:
        return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE
    except (ValueError, TypeError) as error:
        return {"ok": False, "problems": [f"vereditos inutilizáveis: {error}"]}, UNUSABLE
    problems += unread
    report = evaluate(manifest, candidates, gcps, ran, decisions)
    if chooser is not None:
        problems += add_ortho(report, manifest, gcps, (folder, camera[1]), chooser)
    found = _graph(report, manifest, gcps, (folder, verdicts, graph), chooser)
    if isinstance(found, str):
        return {"ok": False, "problems": [found]}, UNUSABLE
    problems += found
    if result is not None and summary is not None:
        problems += _written(manifest, report, summary, run, result, problems)
    report = {"ok": not problems, "profile": run.get("profile"), **report, "problems": problems}
    return report, OK if not problems else PROBLEMS
