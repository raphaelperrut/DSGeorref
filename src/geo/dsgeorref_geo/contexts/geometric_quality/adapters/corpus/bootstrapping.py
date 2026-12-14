"""`dsgeorref ops reference-graph MANIFEST --candidates DIR --verdicts DIR --profile FILE
--sgv-profile FILE --output-profile FILE --out DIR [--root DIR] [--masks DIR]` (EPIC-053
Lote 2, ADR-063, REQ-REF-001): the verified reference graph of a run already verified.

The nodes are the photos of the run's positive pairs (a negative pair tests the direct
matching against a wrong reference: it is no photo of the batch and stays out). A photo
the SGV accepted is a seed. Every other photo with an estimated candidate (rejected or
reviewable) is tried against every seed whose area overlaps its probable area: one attempt
per seed (bootstrap_attempt.py), each giving the photo its own homography and its own SGV
verdict. Among the accepted attempts the photo keeps the best by its own result (least
transfer error, then most coverage); the rest stay as alternatives. A photo without a
candidate, or with no seed overlapping it, is left unresolved with the reason. One hop:
a recovered photo is no seed for another.
The matching profile must be the run's (same SHA-256) and the SGV profile the one of the
verdicts. Writes `reference-graph.json` (reference-graph 1.0.0), the seeds' COGs and every
attempt; prints the summary. Exit 0 every attempt ran; 3 some attempt could not be made
(that photo's reason says so); 1 unusable inputs.
Lote 3: `--approve PAIR --by NAME --reason TEXT` makes reviewable photos a person approved
references (`owner_approved` seeds, ADR-048); `--previous DIR` carries the approvals of an
earlier graph (while the verdict they name stands), and with `--component ID` only that
component is tried again, the rest kept from the earlier graph, refreshed.
"""

import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.domain import homography
from dsgeorref_geo.contexts.georeferencing.domain import output as out
from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

from ...domain import corpus, sgv
from ...domain.corpus.records import Manifest
from .bootstrap_attempt import Photo, Settings, attempt, footprint, overlaps
from .checking import corpus_root, load
from .filesystem import LocalCorpusFiles, OutsideRoot
from .graph_maintenance import approve, carried, load_graph, refreshed
from .masking import masks_of
from .verifying import _terrain, read_verdicts

OK, PROBLEMS, UNUSABLE = 0, 3, 1
GRAPH = "reference-graph.json"


def _photos(
    manifest: Manifest, run: Mapping[str, Any], folder: Path, base: Path, masks: Any
) -> dict[str, Photo]:
    assets = {a.asset_id: a for a in manifest.assets}
    pairs = {p.pair_id: p for p in manifest.pairs}
    files = LocalCorpusFiles(base)
    found = {}
    for row in run["pairs"]:
        pair = pairs[str(row["pair_id"])]
        path = folder / f"{pair.pair_id}.json"
        if pair.kind != "positive" or not path.is_file():
            continue
        target = assets[pair.target_asset_id]
        candidate = load(path, "candidato")
        mask = None if masks is None else masks.get(target.asset_id)
        terrain = None if masks is None else _terrain(masks, target.asset_id, candidate)[0]
        found[pair.pair_id] = Photo(
            pair.pair_id,
            target.asset_id,
            pair.reference_asset_id,
            files.locate(target.path),
            target.sha256,
            float(target.gsd_m or 0.0),
            candidate,
            None if mask is None else Path(mask["folder"]),
            terrain,
        )
    return found


def _nodes(
    photos: Mapping[str, Photo], verdicts: Mapping[str, tuple[str, str | None]], folder: Path
) -> list[g.Node]:
    nodes = []
    for pair_id, photo in photos.items():
        verdict = verdicts.get(pair_id)
        judged = folder / f"{pair_id}.json"
        nodes.append(
            g.Node(
                pair_id,
                photo.asset_id,
                sgv.digest(photo.candidate),
                sgv.digest(load(judged, "veredito")) if verdict and judged.is_file() else None,
                None if verdict is None else verdict[0],
            )
        )
    return nodes


def _neighbours(dependent: Photo, seeds: list[Photo]) -> list[Photo]:
    own = footprint(dependent.candidate)
    if own is None:
        return []
    return [
        s
        for s in seeds
        if s.asset_id != dependent.asset_id
        and (area := footprint(s.candidate)) is not None
        and area[0] == own[0]
        and overlaps(own[1], area[1]) > 0
    ]


def _seed(node: g.Node, photo: Photo) -> g.Edge:
    origin = "sgv_accepted" if node.approval is None else "owner_approved"
    return g.Edge(
        f"{node.node_id}->ref", "seed", node.node_id, g.EXTERNAL + photo.reference_id,
        "verified", origin, origin,
    )  # fmt: skip


def _bootstrap(
    nodes: list[g.Node],
    photos: Mapping[str, Photo],
    settings: Settings,
    only: set[str] | None = None,
) -> tuple[list[g.Edge], dict[str, str], list[str]]:
    """Seeds for every photo that may seed; attempts for the others (in `only`, a retry)."""
    seeds = [photos[n.node_id] for n in nodes if n.may_seed()]
    edges = [_seed(n, photos[n.node_id]) for n in nodes if n.may_seed()]
    diagnostics, problems = {}, []
    for node in nodes:
        if node.may_seed() or (only is not None and node.node_id not in only):
            continue
        dependent = photos[node.node_id]
        if footprint(dependent.candidate) is None:
            diagnostics[node.node_id] = "no_candidate"
            continue
        tried = []
        for seed in _neighbours(dependent, seeds):
            try:
                tried.append(attempt(dependent, seed, settings))
            except (OSError, ValueError) as error:  # GeoreferencingError and SgvError too
                problems.append(f"{node.node_id} por {seed.pair_id}: {error}")
        if not tried:
            diagnostics[node.node_id] = "no_seed_neighbour"
        best = g.choose(tried)
        edges += [e if e is not best else _chosen(e) for e in tried]
    return edges, diagnostics, problems


def _chosen(edge: g.Edge) -> g.Edge:
    return g.Edge(
        edge.edge_id, edge.kind, edge.source, edge.target, edge.state, edge.reason,
        edge.origin, edge.evidence, chosen=True,
    )  # fmt: skip


def _inputs(
    manifest_path: Path, folders: tuple[Path, Path], profiles: tuple[Path, Path, Path]
) -> tuple[Manifest, dict[str, Any], homography.MatchingProfile, sgv.SgvProfile, Any]:
    manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
    run = load(folders[0] / "run.json", "run.json")
    if not isinstance(run, dict) or run.get("corpus_digest") != manifest.digest:
        raise corpus.CorpusError("os candidatos são de outro corpus (corpus_digest)")
    matching = homography.parse_profile(load(profiles[0], "perfil de casamento"))
    if matching.sha256 != run["profile"]["sha256"]:
        raise corpus.CorpusError("o perfil de casamento não é o da rodada (SHA-256)")
    judge = sgv.parse_sgv_profile(load(profiles[1], "perfil do SGV"))
    summary = load(folders[1] / "verify.json", "verify.json")
    if summary.get("sgv_profile", {}).get("sha256") != judge.sha256:
        raise corpus.CorpusError("o perfil do SGV não é o dos vereditos (SHA-256)")
    output = out.parse_output_profile(load(profiles[2], "perfil de saída"))
    return manifest, run, matching, judge, output


def _retry(
    previous: Any, component: str | None, nodes: list[g.Node], folders: tuple[Path, Path]
) -> tuple[set[str] | None, list[g.Edge], dict[str, str]]:
    """What a retry keeps of the previous graph: everything outside `component`, refreshed
    (invalidated where its inputs changed, or where its seed is no seed any more)."""
    if previous is None:
        if component is not None:
            raise corpus.CorpusError("--component exige --previous")
        return None, [], {}
    if component is None:
        return None, [], {}  # a full new attempt, carrying the approvals
    graph = previous[0]
    members = next((c.nodes for c in graph.components if c.component_id == component), None)
    if members is None:
        raise corpus.CorpusError(f"componente fora do grafo anterior: {component}")
    seeds = {n.node_id for n in nodes if n.may_seed()}
    edges, _ = refreshed(graph, folders)
    kept = []
    for edge in edges:
        if edge.kind != "intra" or edge.source in members:
            continue
        if edge.verified and edge.target not in seeds:
            edge = replace(edge, state="invalidated", reason=f"seed_lost:{edge.target}")
        kept.append(edge)
    told = {k: v for k, v in graph.diagnostics.items() if k not in members}
    return set(members), kept, told


def reference_graph_file(
    manifest_path: Path,
    folders: tuple[Path, Path],  # candidates (a georef-run folder), verdicts (georef-verify)
    profiles: tuple[Path, Path, Path],  # matching, SGV, output
    out_dir: Path,
    options: Mapping[str, Any],
) -> tuple[dict[str, Any], int]:
    """`options`: root, env, masks; external (the run's AI matcher, built by BC-009);
    approve, by, reason (reviewable photos a person approves as references, Lote 3);
    previous (the folder of an earlier graph: its approvals are kept) and component (retry
    only that component of it)."""
    try:
        manifest, run, matching, judge, output = _inputs(manifest_path, folders, profiles)
        base = corpus_root(manifest, options.get("root"), options.get("env", {}))
        if base is None:
            raise corpus.CorpusError(
                f"raiz do corpus indisponível: use --root ou {manifest.root_env}"
            )
        masks = None if options.get("masks") is None else masks_of(options["masks"], manifest)
        photos = _photos(manifest, run, folders[0], base, masks)
        documents = {k: p.candidate for k, p in photos.items()}
        verdicts, _, problems = read_verdicts(folders[1], run, documents)
        previous = None if options.get("previous") is None else load_graph(options["previous"])
        nodes = carried(_nodes(photos, verdicts, folders[1]), previous and previous[0])
        nodes = approve(
            nodes, options.get("approve") or (), options.get("by"), options.get("reason")
        )
        only, kept, told = _retry(previous, options.get("component"), nodes, folders)
        out_dir.mkdir(parents=True, exist_ok=True)
    except (ValueError, KeyError, TypeError, OSError, OutsideRoot) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    external = options.get("external")  # running.ExternalRun, from BC-009
    found = None if external is None else (external.matcher, external.use)
    settings = Settings(matching, judge, output, out_dir, found)
    edges, diagnostics, failed = _bootstrap(nodes, photos, settings, only)
    head = {
        "graph_id": f"grafo-{manifest.corpus_id}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "run": {
            "corpus_digest": manifest.digest,
            "run_profile_sha256": matching.sha256,
            "sgv_profile": {
                "profile_id": judge.profile_id,
                "profile_version": judge.profile_version,
                "sha256": judge.sha256,
            },
        },
        "previous": None
        if previous is None
        else {"graph_id": previous[0].graph_id, "sha256": previous[2]},
    }
    document = g.graph_document(
        head, g.GraphProfile(), nodes, edges + kept, {**told, **diagnostics}
    )
    (out_dir / GRAPH).write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    report = _summary(document, run, problems + failed)
    return report, PROBLEMS if report["problems"] else OK


def _summary(
    document: Mapping[str, Any], run: Mapping[str, Any], problems: list[str]
) -> dict[str, Any]:
    resolution = document["resolution"]
    statuses = [r["status"] for r in resolution.values()]
    reasons: dict[str, int] = {}
    for r in resolution.values():
        if r["reason"]:
            reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
    edges = [e for e in document["edges"] if e["kind"] == "intra"]
    return {
        "ok": not problems,
        "graph_id": document["graph_id"],
        "graph": GRAPH,
        "seeds": statuses.count("seed"),
        "dependents": statuses.count("dependent"),
        "unresolved": statuses.count("unresolved"),
        "unresolved_reasons": reasons,
        "attempts": len(edges),
        "verified": sum(e["state"] == "verified" for e in edges),
        "negatives_excluded": sum(r.get("kind") == "negative" for r in run["pairs"]),
        "components": [
            {"component_id": c["component_id"], "status": c["status"], "nodes": c["nodes"]}
            for c in document["components"]
        ],
        "resolution": resolution,
        "problems": problems,
    }
