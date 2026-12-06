"""`dsgeorref ops georef-search-evaluate MANIFEST --search DIR [--root DIR]` (EPIC-022 Lote 4).

Reads the folder `ops georef-search` wrote (search.json bound to this corpus digest,
candidates.json checked against its contract, request.json for the target sizes), reads
the ground truth of each target (the gcp-set of its positive pair, SHA-256 checked) and
prints the search evaluation (domain/corpus/search_evaluation.py). Targets refused by the
search are measured too (no window: no hit). Exit 0: complete; 3: some target without a
usable ground truth; 1: unusable manifest, folder or root.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import search as rd

from ...domain import corpus
from ...domain.corpus.gcp import GcpFile, gcp_violations, parse_gcp_set
from ...domain.corpus.records import Manifest
from ...domain.corpus.search_evaluation import evaluate_search
from .checking import corpus_root, load
from .filesystem import LocalCorpusFiles, OutsideRoot

OK, PROBLEMS, UNUSABLE = 0, 3, 1


def _truths(
    manifest: Manifest, files: LocalCorpusFiles, targets: list[str]
) -> tuple[dict[str, GcpFile], list[str]]:
    entries = {g.gcp_set_id: g for g in manifest.gcp_sets}
    positive = {
        p.target_asset_id: p.gcp_set_id
        for p in manifest.pairs
        if p.kind == "positive" and p.gcp_set_id
    }
    found, problems = {}, []
    for target in targets:
        entry = entries.get(positive.get(target, ""))
        try:
            if entry is None:
                raise corpus.CorpusError("sem par positivo com gabarito")
            if files.size(entry.path) is None or files.sha256(entry.path) != entry.sha256:
                raise corpus.CorpusError("gabarito ausente ou com SHA-256 diferente do manifesto")
            gcp = parse_gcp_set(files.read_json(entry.path))
            if violations := gcp_violations(gcp):
                raise corpus.CorpusError(violations[0])
            found[target] = gcp
        except (OSError, ValueError) as error:
            problems.append(f"{target}: {error}")
    return found, problems


def search_evaluate_file(
    manifest_path: Path, folder: Path, root: Path | None, env: Mapping[str, str]
) -> tuple[dict[str, Any], int]:
    try:
        manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
        summary = load(folder / "search.json", "resumo da busca")
        if not isinstance(summary, dict) or summary.get("corpus_digest") != manifest.digest:
            raise corpus.CorpusError("a busca é de outro corpus (corpus_digest)")
        document = load(folder / "candidates.json", "candidatos da busca")
        rd.parse_candidate_set(document)
        request = load(folder / "request.json", "pedido da busca")
        sizes = {t["target_id"]: (int(t["width"]), int(t["height"])) for t in request["targets"]}
    except (corpus.CorpusError, rd.SearchError, KeyError, TypeError, ValueError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    base = corpus_root(manifest, root, env)
    if base is None:
        problem = f"raiz do corpus indisponível: use --root ou {manifest.root_env}"
        return {"ok": False, "problems": [problem]}, UNUSABLE
    results = {t["target_id"]: t for t in document["targets"]}
    try:
        gcps, problems = _truths(manifest, LocalCorpusFiles(base), list(results))
    except OutsideRoot as error:
        return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE
    report = evaluate_search(manifest, results, sizes, gcps)
    report = {
        "ok": not problems,
        "prior": summary.get("prior"),
        "profile": document["profile"],
        **report,
        "problems": problems,
    }
    return report, OK if not problems else PROBLEMS
