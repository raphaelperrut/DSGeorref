"""What `ops georef-render --graph DIR` renders (EPIC-053 Lote 3, ADR-063).

The graph is checked against the candidates and verdicts as they are now (graph_maintenance
`refreshed`): a photo whose inputs changed since the graph, or that depended on one, is not
rendered. Otherwise:
- a seed the SGV accepted renders from its own candidate, as without the graph;
- a seed a person approved (reviewable, ADR-048) renders from its own candidate too, and
  the render says so;
- a dependent renders from the candidate of its chosen attempt, judged by its own SGV,
  whose files must still be the ones the graph names (SHA-256);
- an unresolved photo is not rendered, with the graph's reason.
With `--project` (EPIC-055 Lote 4), a dependent's product is chosen from the camera pose of
its chosen attempt (`tentativas/<attempt>.camera.json`), as a seed's is from its own.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

from ...domain import corpus, sgv
from .checking import load
from .graph_maintenance import GRAPH, load_graph, refreshed


@dataclass(frozen=True)
class Source:
    """The files a photo renders from, and what the graph adds to its lineage."""

    candidate: Path
    verdict: Path
    extra: tuple[dict[str, Any], ...] = ()
    approved: bool = False
    pose: tuple[Path, str] | None = None  # where its camera pose is (folder, name), Lote 4


class GraphSources:
    def __init__(self, folder: Path, folders: tuple[Path, Path]) -> None:
        self.folder, self.folders = folder, folders
        self.graph, _, self.sha = load_graph(folder)
        edges, _ = refreshed(self.graph, folders, audited=folder)  # fail-closed (ADR-066)
        self.resolution = g.resolve(
            self.graph.nodes, edges, self.graph.diagnostics, self.graph.searches
        )
        self.chosen = {e.source: e for e in edges if e.kind == "intra" and e.chosen}
        self.nodes = {n.node_id: n for n in self.graph.nodes}

    def source(self, pair_id: str) -> Source | str:
        """The files of `pair_id`, or why the graph does not render it."""
        found = self.resolution.get(pair_id)
        if found is None:
            return "foto fora do grafo"
        own = Source(self.folders[0] / f"{pair_id}.json", self.folders[1] / f"{pair_id}.json")
        if found["status"] == "seed":
            approved = self.nodes[pair_id].approval is not None
            extra = (self._graph_input(),)
            return Source(own.candidate, own.verdict, extra, approved, (self.folders[0], pair_id))
        if found["status"] != "dependent":
            return f"grafo: {found['reason']}"
        return self._dependent(pair_id, self.chosen[pair_id])

    def summary(self, rendered: Mapping[str, Any]) -> dict[str, Any]:
        mine = {k: self.resolution[k] for k in rendered if k in self.resolution}
        return {
            "graph_id": self.graph.graph_id,
            "sha256": self.sha,
            "dependents": {k: v["via"] for k, v in mine.items() if v["status"] == "dependent"},
            "approved": sorted(k for k in mine if self.nodes[k].approval is not None),
        }

    def _graph_input(self) -> dict[str, Any]:
        return {
            "role": "reference_graph",
            "name": GRAPH,
            "sha256": self.sha,
            "origin": {"kind": "artifact_set", "id": self.graph.graph_id},
        }

    def _dependent(self, pair_id: str, edge: g.Edge) -> Source:
        attempts = self.folder / "tentativas"
        candidate = attempts / f"{edge.edge_id}.json"
        verdict = attempts / f"{edge.edge_id}.verdict.json"
        evidence = edge.evidence
        if (
            evidence is None
            or sgv.digest(load(candidate, "candidato da tentativa")) != evidence.candidate_sha256
            or sgv.digest(load(verdict, "veredito da tentativa")) != evidence.verdict_sha256
        ):
            raise corpus.CorpusError("a tentativa escolhida não é a que o grafo registrou")
        leaned = tuple(self._leaned(node) for node in edge.leans_on)
        extra = (self._graph_input(), *leaned)
        return Source(candidate, verdict, extra, pose=(attempts, edge.edge_id))

    def _leaned(self, node: str) -> dict[str, Any]:
        """A photo the chosen attempt leaned on (each one of a mosaic): a seed's candidate,
        or, for a photo recovered at hop 1 (a support at hop 2, ADR-065), the candidate of
        the attempt that recovered it. A hop-2 mosaic may join both."""
        support = self.chosen.get(node)
        if support is None:
            path, name = self.folders[0] / f"{node}.json", f"candidatos/{node}.json"
            role, origin = "seed_candidate", f"georef-seed-{node}"
        else:
            attempt = support.edge_id
            path, name = (
                self.folder / "tentativas" / f"{attempt}.json",
                f"tentativas/{attempt}.json",
            )
            role, origin = "support_candidate", self.graph.graph_id
        return {
            "role": role,
            "name": name,
            "sha256": sgv.digest(load(path, "candidato em que a tentativa se apoiou")),
            "origin": {"kind": "artifact_set", "id": origin},
        }


def own(folders: tuple[Path, Path], pair_id: str) -> Source:
    """Without a graph: the run's own candidate and verdict."""
    own = (folders[0] / f"{pair_id}.json", folders[1] / f"{pair_id}.json")
    return Source(*own, pose=(folders[0], pair_id))


def sources_of(options: Mapping[str, Any], folders: tuple[Path, Path]) -> GraphSources | None:
    graph = options.get("graph")
    return None if graph is None else GraphSources(Path(graph), folders)
