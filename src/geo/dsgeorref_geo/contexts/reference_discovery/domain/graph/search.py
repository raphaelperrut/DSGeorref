"""The neighbour search of each dependent (EPIC-055, ADR-065, REQ-DIS-002, REQ-MOS-002).

The candidates of a dependent come from two sources: neighbours whose probable area
overlaps its own, and photos the provisional components link to it (EPIC-054), which also
serves a photo with no candidate of its own. They are ranked by the provisional score,
then by the overlap, then by name; those that can never be tried are `incompatible`, with
why. The budget (attempts per photo and in all) takes the first compatible ones, in rank
order; the rest are `not_examined`, with which budget ran out, so a widened retry knows
what is left. Nothing here proves anything: an attempt still needs the dependent's own SGV.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace

from .errors import GraphError
from .model import Candidate, Edge, GraphProfile

Searches = Mapping[str, Sequence[Candidate]]


def ranked(candidates: Iterable[Candidate]) -> list[Candidate]:
    def key(c: Candidate) -> tuple[float, float, str]:
        return (-(c.score or 0.0), -(c.overlap or 0.0), c.node)

    return sorted(candidates, key=key)


def plan(
    candidates: Iterable[Candidate], profile: GraphProfile, left: int | None
) -> list[Candidate]:
    """The candidates of one dependent with the budget applied: the first compatible ones
    are to be tried (`tried`), at most `attempts_per_photo` and `left` (what remains of the
    run's budget; None: no limit); the other compatible ones are `not_examined`."""
    found, tried = [], 0
    for candidate in ranked(candidates):
        if candidate.state == "incompatible":
            found.append(candidate)
            continue
        if tried >= profile.attempts_per_photo:
            found.append(replace(candidate, state="not_examined", reason="budget_photo"))
        elif left is not None and tried >= left:
            found.append(replace(candidate, state="not_examined", reason="budget_total"))
        else:
            found.append(replace(candidate, state="tried", reason=None))
            tried += 1
    return found


def check_searches(searches: Searches, edges: Sequence[Edge], profile: GraphProfile) -> None:
    """A search agrees with the edges: a candidate is `tried` exactly when an intra edge of
    its dependent leans on it; a dependent never has more attempts than its budget, nor the
    run more than the total; and `not_examined` only when a budget was really spent."""
    attempts: dict[str, list[Edge]] = {}
    for edge in edges:
        if edge.kind == "intra":
            attempts.setdefault(edge.source, []).append(edge)
    if any(len(a) > profile.attempts_per_photo for a in attempts.values()):
        raise GraphError("busca: mais tentativas que o orçamento por foto")
    total = sum(len(a) for a in attempts.values())
    if profile.attempts_total is not None and total > profile.attempts_total:
        raise GraphError("busca: mais tentativas que o orçamento total")
    for dependent, candidates in searches.items():
        _check_one(dependent, candidates, attempts.get(dependent, []), (profile, total))


def _check_one(
    dependent: str,
    candidates: Sequence[Candidate],
    mine: Sequence[Edge],
    budget: tuple[GraphProfile, int],
) -> None:
    profile, total = budget
    nodes = [c.node for c in candidates]
    if len(set(nodes)) != len(nodes) or dependent in nodes:
        raise GraphError(f"busca de {dependent}: candidata repetida ou a própria foto")
    leaned = {n for e in mine for n in e.leans_on}
    tried = {c.node for c in candidates if c.state == "tried"}
    if tried != leaned:
        raise GraphError(f"busca de {dependent}: tentadas não conferem com as arestas")
    spent = {
        "budget_photo": len(mine) >= profile.attempts_per_photo,
        "budget_total": profile.attempts_total is not None and total >= profile.attempts_total,
    }
    for c in candidates:
        if c.state == "not_examined" and not spent.get(c.reason or "", False):
            raise GraphError(f"busca de {dependent}: {c.node} não examinada sem orçamento gasto")


def summary(searches: Searches) -> dict[str, int]:
    """How many candidates the dependents had, and what was done with them."""
    every = [c for candidates in searches.values() for c in candidates]
    counts = {
        state: sum(c.state == state for c in every)
        for state in ("tried", "incompatible", "not_examined")
    }
    return {"dependents": len(searches), "candidates": len(every), **counts}


def retrieval_recall(
    searches: Searches, truth: set[frozenset[str]]
) -> dict[str, float | int | None]:
    """Of the true neighbours of the dependents (pairs from the ground truth), how many the
    search found (in its candidates) and how many it tried within the budget."""
    expected = {p for p in truth if any(d in p for d in searches)}
    found = {frozenset((d, c.node)) for d, cs in searches.items() for c in cs}
    tried = {frozenset((d, c.node)) for d, cs in searches.items() for c in cs if c.state == "tried"}

    def share(hit: set[frozenset[str]]) -> float | None:
        return None if not expected else round(len(hit & expected) / len(expected), 4)

    return {
        "true_neighbours": len(expected),
        "found": len(found & expected),
        "tried": len(tried & expected),
        "recall_found": share(found),
        "recall_tried": share(tried),
    }
