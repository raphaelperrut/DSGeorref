"""The audit of the direct evidence of a reference graph (EPIC-056 Lote 2, ADR-066 D3,
REQ-REF-002): every intra edge says what it rests on by SHA-256, and here the files say
whether that holds.

For each intra edge not yet invalidated, in the graph's folder (`tentativas/<edge>`):
- `candidate`: the attempt's candidate is the one the edge names;
- `verdict`: the attempt's SGV verdict is the one the edge names, it judges that very
  candidate (its `candidate_sha256`) and says what the edge says;
- `not_the_dependent`: the candidate is of the dependent photo (its target is the photo the
  run's own candidate of that pair names): the SGV that accepted it is the dependent's own;
- `pose`: the attempt's camera pose is the one the edge names (from reference-graph 1.3.0);
- `reference`: the candidate was matched against the raster the edge names, and that raster
  is the render of the photos the edge leans on (`seeds/`, `apoios/` or `mosaicos/`), when
  the render is in the folder (a retry keeps no renders of the edges it carries over).
A photo whose edge fails is treated as changed (`evidence_mismatch:<what>`): its edges and
everything leaning on it are invalidated, fail-closed.
"""

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

from ...domain import sgv
from .bootstrap_attempt import pose_digest
from .checking import load

RENDERS = ("seeds", "apoios", "mosaicos")


def _file_sha(path: Path, cache: dict[Path, str]) -> str:
    if path not in cache:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                digest.update(block)
        cache[path] = digest.hexdigest()
    return cache[path]


def _render(folder: Path, edge: g.Edge) -> Path | None:
    """The render the edge's reference was made from, when it is in the graph's folder."""
    name = edge.target if not edge.mosaic else "+".join(edge.leans_on)
    for kind in RENDERS:
        path = folder / kind / name / "technical.tif"
        if path.is_file():
            return path
    return None


def _problem(
    edge: g.Edge, folder: Path, dependent: Mapping[str, Any] | None, cache: dict[Path, str]
) -> str | None:
    """What does not hold in one edge's direct evidence, if anything."""
    evidence = edge.evidence
    if evidence is None:
        return "candidate"
    base = folder / "tentativas" / edge.edge_id
    candidate_path, verdict_path = Path(f"{base}.json"), Path(f"{base}.verdict.json")
    if not candidate_path.is_file() or not verdict_path.is_file():
        return "candidate" if not candidate_path.is_file() else "verdict"
    candidate = load(candidate_path, "candidato da tentativa")
    verdict = load(verdict_path, "veredito da tentativa")
    if sgv.digest(candidate) != evidence.candidate_sha256:
        return "candidate"
    if sgv.digest(verdict) != evidence.verdict_sha256 or verdict.get("verdict") != evidence.verdict:
        return "verdict"
    if verdict.get("candidate_sha256") != evidence.candidate_sha256:
        return "verdict_of_another_candidate"
    if dependent is not None and candidate["target"]["sha256"] != dependent["target"]["sha256"]:
        return "not_the_dependent"
    pose = (folder / "tentativas", edge.edge_id)
    if evidence.pose_sha256 is not None and pose_digest(pose) != evidence.pose_sha256:
        return "pose"
    return _reference_problem(edge, folder, candidate, cache)


def _reference_problem(
    edge: g.Edge, folder: Path, candidate: Mapping[str, Any], cache: dict[Path, str]
) -> str | None:
    expected = edge.evidence.reference_sha256 if edge.evidence is not None else None
    if expected is None:
        return None  # a graph made before reference-graph 1.3.0
    if candidate["reference"]["sha256"] != expected:
        return "reference"
    render = _render(folder, edge)
    if render is not None and _file_sha(render, cache) != expected:
        return "reference"
    return None


def audit(graph: g.ReferenceGraph, folder: Path, candidates: Path) -> dict[str, str]:
    """The dependents whose direct evidence does not hold, with what fails (one per photo:
    the first edge found). `candidates`: the run's candidates folder."""
    found: dict[str, str] = {}
    cache: dict[Path, str] = {}
    for edge in graph.edges:
        if edge.kind != "intra" or edge.state == "invalidated" or edge.source in found:
            continue
        own = candidates / f"{edge.source}.json"
        dependent = load(own, "candidato da rodada") if own.is_file() else None
        problem = _problem(edge, folder, dependent, cache)
        if problem is not None:
            found[edge.source] = f"evidence_mismatch:{problem}"
    return found
