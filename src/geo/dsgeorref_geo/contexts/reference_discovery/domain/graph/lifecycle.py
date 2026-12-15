"""The edges' state machine across versions of the graph (EPIC-056, ADR-066, D1).

A graph is immutable; a new attempt (`--previous`, with `--component` or `--widen`, or a
full new attempt) makes a new graph. Between the earlier graph and the new one, an intra
edge may only:

- stay as it was: the same evidence, the same state, the same choice;
- go from `verified` or `refused` to `invalidated`: an input it rests on changed (the
  candidate, the verdict or the camera pose of a photo; ADR-063, ADR-066);
- anything else (new evidence, a new state, appear or disappear) only for a photo the new
  attempt tried again: its edges are that attempt's.

Nothing goes back from `invalidated` (or from `refused`) to `verified` without new
evidence: an edge is only ever verified by an attempt of its own. Seed edges follow the
verdicts and approvals of the run (ADR-048) and are not part of this machine.
"""

from collections.abc import Collection, Sequence

from .errors import GraphError
from .model import Edge

TRANSITIONS = {  # same evidence: the states an edge may go to from each
    "verified": ("verified", "invalidated"),
    "refused": ("refused", "invalidated"),
    "invalidated": ("invalidated",),
}


def check_transition(
    earlier: Sequence[Edge], edges: Sequence[Edge], redone: Collection[str] | None
) -> None:
    """The new graph's intra edges follow from the earlier graph's (fail-closed);
    `redone`: the photos the new attempt tried again (None: all of them, a full new
    attempt, which keeps nothing)."""
    before = {e.edge_id: e for e in earlier if e.kind == "intra"}
    after = {e.edge_id: e for e in edges if e.kind == "intra"}

    def again(edge: Edge) -> bool:
        return redone is None or edge.source in redone

    for edge_id, edge in after.items():
        if again(edge):
            continue  # tried again: its edges are the new attempt's, whatever they were
        old = before.get(edge_id)
        if old is None or old.evidence != edge.evidence:
            raise GraphError(f"aresta {edge_id}: evidência nova sem nova tentativa da foto")
        if edge.state not in TRANSITIONS[old.state]:
            raise GraphError(f"aresta {edge_id}: {old.state} → {edge.state} sem evidência nova")
        if edge.chosen != old.chosen:
            raise GraphError(f"aresta {edge_id}: escolha trocada sem nova tentativa da foto")
    for edge_id, old in before.items():
        if edge_id not in after and not again(old):
            raise GraphError(f"aresta {edge_id}: sumiu sem nova tentativa da foto")
