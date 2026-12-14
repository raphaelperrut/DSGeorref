"""`dsgeorref ops reference-graph MANIFEST --candidates DIR --verdicts DIR --profile FILE
--sgv-profile FILE --output-profile FILE --out DIR [--root DIR] [--masks DIR]` (EPIC-053
Lote 2, ADR-063, REQ-REF-001): the verified reference graph of a run already verified.

The nodes are the photos of the run's positive pairs (a negative pair tests the direct
matching against a wrong reference: it is no photo of the batch and stays out). A photo
the SGV accepted is a seed. Every other photo is a dependent, tried against its neighbours
by the budgeted search (graph_search.py, EPIC-055, ADR-065): one attempt per neighbour
(bootstrap_attempt.py), each giving the photo its own homography and its own SGV verdict.
Among the accepted attempts the photo keeps the best by its own result (least transfer
error, then most coverage); the rest stay as alternatives. A photo with nothing to try is
left unresolved with the reason; one whose budget ran out says `budget_exhausted`.
The matching profile must be the run's (same SHA-256) and the SGV profile the one of the
verdicts. Writes `reference-graph.json` (reference-graph 1.1.0), the seeds' COGs (and, at
hop 2, the supporting photos' in `apoios/`) and every attempt; prints the summary, with
the search's telemetry. Exit 0 every attempt ran; 3 some attempt could not be made (that
photo's reason says so); 1 unusable inputs.
Lote 3: `--approve PAIR --by NAME --reason TEXT` makes reviewable photos a person approved
references (`owner_approved` seeds, ADR-048); `--previous DIR` carries the approvals of an
earlier graph (while the verdict they name stands), and with `--component ID` only that
component is tried again, the rest kept from the earlier graph, refreshed.
EPIC-055 Lote 2: `--components FILE|DIR` adds the provisional components' neighbours (a
photo with no candidate is tried through them); `--max-depth 1|2`, `--attempts-per-photo
N` and `--attempts-total N` set the search's profile (defaults 1, 3, no limit).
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
from . import graph_search as gs
from .bootstrap_attempt import Photo, Settings
from .checking import corpus_root, load
from .filesystem import LocalCorpusFiles, OutsideRoot
from .graph_maintenance import approve, carried, load_graph, refreshed
from .graph_search import Hints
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


def _seed(node: g.Node, photo: Photo) -> g.Edge:
    origin = "sgv_accepted" if node.approval is None else "owner_approved"
    return g.Edge(
        f"{node.node_id}->ref", "seed", node.node_id, g.EXTERNAL + photo.reference_id,
        "verified", origin, origin,
    )  # fmt: skip


def _bootstrap(
    nodes: list[g.Node],
    photos: Mapping[str, Photo],
    settings: tuple[Settings, g.GraphProfile, Hints],
    retry: tuple[set[str] | None, list[g.Edge], list[Path]],
) -> tuple[list[g.Edge], gs.Found]:
    """Seeds for every photo that may seed; the search for the others (in `only`, a retry,
    which keeps `kept`, whose attempts are in the folders given)."""
    only, kept, folders = retry
    seeds = [n.node_id for n in nodes if n.may_seed()]
    edges = [_seed(n, photos[n.node_id]) for n in nodes if n.may_seed()]
    dependents = [
        n.node_id for n in nodes if not n.may_seed() and (only is None or n.node_id in only)
    ]
    found = gs.search(photos, seeds, dependents, settings, (kept, folders))
    return edges + found.edges, found


def graph_profile(options: Mapping[str, Any], previous: Any) -> g.GraphProfile:
    """The search's profile (ADR-065): the defaults, or a retry's previous graph's, with
    what the options say over them. A retry of one component keeps the previous profile."""
    base = g.GraphProfile() if previous is None else previous[0].profile
    wanted = {
        "max_depth": options.get("max_depth"),
        "attempts_per_photo": options.get("attempts_per_photo"),
        "attempts_total": options.get("attempts_total"),
    }
    profile = replace(base, **{k: v for k, v in wanted.items() if v is not None})
    retry = options.get("component") is not None and previous is not None
    if retry and profile != previous[0].profile:
        raise corpus.CorpusError("--component usa o perfil de busca do grafo anterior")
    return profile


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
) -> tuple[set[str] | None, list[g.Edge], dict[str, str], dict[str, tuple[g.Candidate, ...]]]:
    """What a retry keeps of the previous graph: everything outside `component`, refreshed
    (invalidated where its inputs changed, or where its seed is no seed any more), with the
    searches of the photos outside it (ADR-065)."""
    if previous is None:
        if component is not None:
            raise corpus.CorpusError("--component exige --previous")
        return None, [], {}, {}
    if component is None:
        return None, [], {}, {}  # a full new attempt, carrying the approvals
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
    return set(members), kept, *_outside(graph, set(members))


def _outside(
    graph: g.ReferenceGraph, members: set[str]
) -> tuple[dict[str, str], dict[str, tuple[g.Candidate, ...]]]:
    """The diagnostics and searches a component retry keeps: those of the other photos."""
    told = {k: v for k, v in graph.diagnostics.items() if k not in members}
    return told, {k: v for k, v in graph.searches.items() if k not in members}


def _prepare(
    manifest_path: Path,
    folders: tuple[Path, Path],
    profiles: tuple[Path, Path, Path],
    options: Mapping[str, Any],
) -> dict[str, Any]:
    """Everything the graph is made from, read and checked (raises on unusable input)."""
    manifest, run, matching, judge, output = _inputs(manifest_path, folders, profiles)
    base = corpus_root(manifest, options.get("root"), options.get("env", {}))
    if base is None:
        raise corpus.CorpusError(f"raiz do corpus indisponível: use --root ou {manifest.root_env}")
    masks = None if options.get("masks") is None else masks_of(options["masks"], manifest)
    photos = _photos(manifest, run, folders[0], base, masks)
    documents = {k: p.candidate for k, p in photos.items()}
    verdicts, _, problems = read_verdicts(folders[1], run, documents)
    previous = None if options.get("previous") is None else load_graph(options["previous"])
    nodes = carried(_nodes(photos, verdicts, folders[1]), previous and previous[0])
    nodes = approve(nodes, options.get("approve") or (), options.get("by"), options.get("reason"))
    assets = {a.asset_id for a in manifest.assets}
    return {
        "manifest": manifest,
        "run": run,
        "profiles": (matching, judge, output),
        "photos": photos,
        "problems": problems,
        "previous": previous,
        "nodes": nodes,
        "retry": _retry(previous, options.get("component"), nodes, folders),
        "graph_profile": graph_profile(options, previous),
        "hints": gs.hints(options.get("components"), photos, assets),
    }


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
    only that component of it); components (the provisional components, EPIC-054),
    max_depth, attempts_per_photo and attempts_total (the search, EPIC-055 Lote 2)."""
    try:
        made = _prepare(manifest_path, folders, profiles, options)
        out_dir.mkdir(parents=True, exist_ok=True)
    except (ValueError, KeyError, TypeError, OSError, OutsideRoot) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    external = options.get("external")  # running.ExternalRun, from BC-009
    matcher = None if external is None else (external.matcher, external.use)
    matching, judge, output = made["profiles"]
    settings = Settings(matching, judge, output, out_dir, matcher)
    only, kept, told, kept_searches = made["retry"]
    earlier = [] if options.get("previous") is None else [Path(options["previous"])]
    profile = made["graph_profile"]
    edges, found = _bootstrap(
        made["nodes"], made["photos"], (settings, profile, made["hints"]), (only, kept, earlier)
    )
    previous, manifest = made["previous"], made["manifest"]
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
        head, profile, made["nodes"], edges + kept, {**told, **found.diagnostics},
        {**kept_searches, **found.searches},
    )  # fmt: skip
    (out_dir / GRAPH).write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    report = _summary(document, made["run"], made["problems"] + found.problems)
    report["search"] = {**g.summary(found.searches), "waves": found.waves}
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
        "profile": document["profile"],
        "seeds": statuses.count("seed"),
        "dependents": statuses.count("dependent"),
        "unresolved": statuses.count("unresolved"),
        "unresolved_reasons": reasons,
        "attempts": len(edges),
        "verified": sum(e["state"] == "verified" for e in edges),
        "by_hop": _by_hop(edges),
        "negatives_excluded": sum(r.get("kind") == "negative" for r in run["pairs"]),
        "components": [
            {"component_id": c["component_id"], "status": c["status"], "nodes": c["nodes"]}
            for c in document["components"]
        ],
        "resolution": resolution,
        "problems": problems,
    }


def _by_hop(edges: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Attempts and photos recovered at each hop (ADR-065)."""
    return {
        str(hop): {
            "attempts": sum(e["hop"] == hop for e in edges),
            "recovered": sum(
                e["hop"] == hop and e["chosen"] and e["state"] == "verified" for e in edges
            ),
        }
        for hop in sorted({e["hop"] for e in edges})
    }
