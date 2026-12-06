"""Lineage across provenance documents (BC-013, EPIC-026 Lote 2, REQ-ART-001).

`check_lineage` takes the provenance documents of a project (already read, one per
artifact set) and the project's known assets, and lists every way the lineage is broken:
- an artifact set is described more than once (its id repeats);
- an input from an `asset` that is not known, of another project or with another SHA-256;
- an input from an `artifact_set` that is not described, of another project, that did not
  produce an item with that SHA-256, or that failed;
- a cycle among artifact sets (lineage is a DAG, SPEC-005 §32);
- a `pinned` set derived from a set that is not pinned: retention would delete a parent
  the child must keep explaining.
`external` inputs are recorded by SHA-256 and not followed. The result also gives, per
set, its parent sets and assets, for reports and for the catalog (EPIC-046).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .model import Input, Provenance


@dataclass(frozen=True)
class Asset:
    id: str
    project: str
    sha256: str


@dataclass
class Node:
    provenance: Provenance
    parent_sets: list[str] = field(default_factory=list)
    assets: list[str] = field(default_factory=list)
    external: list[str] = field(default_factory=list)


def _asset_input(item: Input, record: Provenance, assets: Mapping[str, Asset]) -> str | None:
    asset = assets.get(item.origin[1])
    if asset is None:
        return f"asset desconhecido: {item.origin[1]}"
    if asset.project != record.project:
        return f"asset {asset.id} é de outro projeto ({asset.project})"
    if asset.sha256 != item.sha256:
        return f"asset {asset.id} tem outro SHA-256"
    return None


def _set_input(item: Input, record: Provenance, nodes: Mapping[str, Node]) -> str | None:
    parent = nodes.get(item.origin[1])
    if parent is None:
        return f"conjunto de artefatos não descrito: {item.origin[1]}"
    p = parent.provenance
    if p.project != record.project:
        return f"conjunto {p.artifact_set_id} é de outro projeto ({p.project})"
    if item.sha256 not in {i.sha256 for i in p.items}:
        return f"conjunto {p.artifact_set_id} não produziu um item com esse SHA-256"
    if p.status != "succeeded":
        return f"conjunto {p.artifact_set_id} falhou e não serve de entrada"
    if record.retention == "pinned" and p.retention != "pinned":
        return f"conjunto fixado (pinned) deriva de {p.artifact_set_id}, que não é fixado"
    return None


def _cycles(nodes: Mapping[str, Node]) -> list[str]:
    """Depth-first search; each cycle is reported once, as the path that closes it."""
    done: set[str] = set()
    found: list[str] = []

    def visit(name: str, path: list[str]) -> None:
        path = [*path, name]
        for parent in nodes[name].parent_sets:
            if parent in path:
                found.append(" → ".join([*path[path.index(parent) :], parent]))
            elif parent in nodes and parent not in done:
                visit(parent, path)
        done.add(name)

    for name in sorted(nodes):
        if name not in done:
            visit(name, [])
    return [f"ciclo de lineage: {c}" for c in found]


def check_lineage(
    records: Iterable[Provenance], assets: Iterable[Asset]
) -> tuple[dict[str, Node], list[str]]:
    known = {a.id: a for a in assets}
    nodes: dict[str, Node] = {}
    problems: list[str] = []
    for record in records:
        if record.artifact_set_id in nodes:
            problems.append(f"{record.artifact_set_id}: descrito mais de uma vez")
            continue
        nodes[record.artifact_set_id] = Node(record)
    for name, node in nodes.items():
        for item in node.provenance.inputs:
            kind, origin = item.origin
            if kind == "asset":
                problem = _asset_input(item, node.provenance, known)
                node.assets.append(origin)
            elif kind == "artifact_set":
                problem = _set_input(item, node.provenance, nodes)
                node.parent_sets.append(origin)
            else:
                problem = None
                node.external.append(origin)
            if problem:
                problems.append(f"{name}, entrada {item.role}: {problem}")
    return nodes, problems + _cycles(nodes)
