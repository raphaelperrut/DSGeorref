"""EPIC-055 Lote 1: the budgeted neighbour search, hops and mosaics of the reference graph
(ADR-065, REQ-DIS-002, REQ-MOS-002).

Strip A: s1, s2 and s4 are seeds; d3 failed directly and has five candidates: s2 and s4
from the overlap of their probable areas and the provisional components, s1 from the
components only, x9 in conflict (another strip in the components: incompatible), s5 far
behind. The budget lets two be tried. Strip B: b1 alone, no seed, no candidate."""

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

ROOT = Path(__file__).resolve().parents[4]
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/grafo-de-referencias"
REF = "external:cbers-teste"


def sha(text: str) -> str:
    return (text.encode().hex() * 64)[:64]


def node(node_id: str, verdict: str | None) -> g.Node:
    judged = None if verdict is None else sha(f"v-{node_id}")
    candidate = None if verdict is None else sha(f"c-{node_id}")
    return g.Node(node_id, f"foto-{node_id}", candidate, judged, verdict)


def seed(source: str) -> g.Edge:
    return g.Edge(f"{source}->ref", "seed", source, REF, "verified", "sgv_accepted", "sgv_accepted")


def intra(source: str, target: str, verdict: str, **kw: Any) -> g.Edge:
    state = "verified" if verdict == "accepted" else "refused"
    evidence = g.Evidence(
        sha(f"c-{source}-{target}"),
        sha(f"v-{source}-{target}"),
        verdict,
        kw.pop("transfer", 15.0),
        kw.pop("coverage", 0.6),
        0.5,
    )
    return g.Edge(
        f"{source}->{target}",
        "intra",
        source,
        target,
        state,
        f"sgv_{verdict}",
        None,
        evidence,
        **kw,
    )


def candidate(
    name: str,
    sources: tuple[str, ...],
    score: float | None,
    overlap: float | None,
    state: str = "tried",
    reason: str | None = None,
) -> g.Candidate:
    return g.Candidate(name, sources, score, overlap, state, reason)


NODES = (
    *(node(n, "accepted") for n in ("s1", "s2", "s4", "s5", "x9")),
    node("d3", "rejected"),
    node("b1", None),
)
HEAD = {"graph_id": "g", "created_at": "x", "run": {}, "previous": None}
BUDGET = g.GraphProfile(attempts_per_photo=2)


def found_for_d3() -> list[g.Candidate]:
    """Before the budget: every compatible candidate is to be tried; `plan` decides."""
    return [
        candidate("s1", ("provisional",), 0.54, None),
        candidate("s2", ("overlap", "provisional"), 0.6, 0.55),
        candidate("s4", ("overlap", "provisional"), 0.6, 0.30),
        candidate("x9", ("provisional",), 0.0, None, "incompatible", "provisional_conflict"),
        candidate("s5", ("overlap",), None, 0.05),
    ]


def test_budgeted_neighbor_retrieval_recall_and_unexamined_state() -> None:
    """REQ-DIS-002: the search is ranked and budgeted; what the budget left out is
    `not_examined` with the budget that ran out, apart from what is `incompatible`; a
    photo with nothing verified among what was tried and something left says
    `budget_exhausted`, never that its neighbours were refused; recall is measured on what
    was found and what was tried."""
    planned = g.plan(found_for_d3(), BUDGET, left=None)
    assert [(c.node, c.state, c.reason) for c in planned] == [
        ("s2", "tried", None),  # same score as s4, larger overlap
        ("s4", "tried", None),
        ("s1", "not_examined", "budget_photo"),
        ("s5", "not_examined", "budget_photo"),
        ("x9", "incompatible", "provisional_conflict"),
    ]
    assert [c.state for c in g.plan(found_for_d3(), g.GraphProfile(), left=1)][:3] == [
        "tried",
        "not_examined",
        "not_examined",
    ]
    assert g.plan(found_for_d3(), g.GraphProfile(), left=1)[1].reason == "budget_total"
    edges = [
        *(seed(s) for s in ("s1", "s2", "s4", "s5", "x9")),
        intra("d3", "s2", "rejected"),
        intra("d3", "s4", "reviewable"),
    ]
    made = g.graph_document(HEAD, BUDGET, NODES, edges, {"b1": "no_candidate"}, {"d3": planned})
    built = g.parse_graph(made)
    assert built.resolution["d3"] == {
        "status": "unresolved",
        "via": None,
        "reason": "budget_exhausted",
    }
    assert built.resolution["b1"]["reason"] == "no_candidate"
    assert g.summary(built.searches) == {
        "dependents": 1,
        "candidates": 5,
        "tried": 2,
        "incompatible": 1,
        "not_examined": 2,
    }
    truth = {frozenset(("d3", "s2")), frozenset(("d3", "s1")), frozenset(("d3", "q7"))}
    assert g.retrieval_recall(built.searches, truth) == {
        "true_neighbours": 3,
        "found": 2,
        "tried": 1,
        "recall_found": 0.6667,
        "recall_tried": 0.3333,
    }
    # Without a budget spent, a candidate left aside is not "not examined".
    loose = g.GraphProfile(attempts_per_photo=3)
    with pytest.raises(g.GraphError, match="sem orçamento gasto"):
        g.graph_document(HEAD, loose, NODES, edges, {}, {"d3": planned})
    # Nor may a search claim an attempt that no edge records, or exceed the budget.
    with pytest.raises(g.GraphError, match="não conferem"):
        g.graph_document(HEAD, BUDGET, NODES, edges[:-1], {}, {"d3": planned})
    three = [*edges, intra("d3", "s1", "rejected")]
    with pytest.raises(g.GraphError, match="orçamento por foto"):
        g.graph_document(HEAD, BUDGET, NODES, three, {}, {})


def test_budgeted_neighbor_graph_disconnected_components_and_singletons() -> None:
    """REQ-MOS-002: a budgeted, two-hop search keeps disjoint components apart and lone
    photos alone: e2 leans on e1, recovered at hop 1 from seed s1; f1 has no seed and
    stays apart; g1 has nothing at all and stays alone."""
    nodes = (
        node("s1", "accepted"),
        node("e1", "rejected"),
        node("e2", "rejected"),
        node("f1", "rejected"),
        node("f2", "rejected"),
        node("g1", None),
    )
    edges = [
        seed("s1"),
        intra("e1", "s1", "accepted", chosen=True),
        intra("e2", "e1", "accepted", chosen=True, hop=2),
        intra("f1", "f2", "rejected", hop=2),
    ]
    two = g.GraphProfile(max_depth=2)
    built = g.parse_graph(g.graph_document(HEAD, two, nodes, edges, {"g1": "no_candidate"}))
    assert built.resolution["e2"] == {"status": "dependent", "via": "e1", "reason": None}
    groups = {c.nodes: c.status for c in built.components}
    assert groups[("e1", "e2", "s1")] == "anchored"
    assert groups[("f1",)] == groups[("f2",)] == groups[("g1",)] == "isolated"
    # A second hop is refused with a one-hop profile, and never leans on a seed's
    # neighbour that was not itself recovered at hop 1.
    with pytest.raises(g.GraphError, match="max_depth"):
        g.graph_document(HEAD, g.GraphProfile(), nodes, edges, {})
    wrong = [seed("s1"), intra("e2", "e1", "accepted", chosen=True, hop=2)]
    with pytest.raises(g.GraphError, match="salto 1"):
        g.graph_document(HEAD, two, nodes, wrong, {})
    # When e1's verdict changes, e2 loses its footing too.
    after = g.invalidate(edges, {"e1": "verdict_changed"})
    assert g.resolve(nodes, after)["e2"]["reason"] == "invalidated"


def test_a_mosaic_joins_the_dependent_to_every_photo_of_its_reference() -> None:
    nodes = (node("s1", "accepted"), node("s2", "accepted"), node("d", "rejected"))
    edges = [seed("s1"), seed("s2"), intra("d", "s1", "accepted", chosen=True, mosaic=("s2",))]
    with pytest.raises(g.GraphError, match="mosaico"):
        g.graph_document(HEAD, g.GraphProfile(), nodes, edges, {})
    built = g.parse_graph(g.graph_document(HEAD, g.GraphProfile(mosaic=True), nodes, edges, {}))
    assert [c.nodes for c in built.components] == [("d", "s1", "s2")]
    assert built.resolution["d"]["via"] == "s1"


def test_the_1_1_0_document_follows_its_contract_and_a_1_0_0_graph_is_still_read() -> None:
    edges = [
        *(seed(s) for s in ("s1", "s2", "s4", "s5", "x9")),
        intra("d3", "s2", "rejected"),
        intra("d3", "s4", "reviewable"),
    ]
    planned = g.plan(found_for_d3(), BUDGET, left=None)
    made = g.graph_document(
        HEAD
        | {
            "run": {
                "corpus_digest": sha("c"),
                "run_profile_sha256": sha("p"),
                "sgv_profile": {"profile_id": "s", "profile_version": "0", "sha256": sha("s")},
            }
        },
        BUDGET,
        NODES,
        edges,
        {},
        {"d3": planned},
    )
    jsonschema.validate(made, json.loads((CONTRACT / "reference-graph.schema.json").read_text()))
    old = {k: v for k, v in made.items() if k != "search"} | {
        "schema_version": "1.0.0",
        "profile": {"max_depth": 1, "choice": "transfer_error_then_coverage"},
    }
    for edge in old["edges"]:
        edge.pop("hop"), edge.pop("mosaic")
    old["resolution"]["d3"]["reason"] = "all_neighbours_refused"  # no search: no budget said
    read = g.parse_graph(old)
    assert read.profile.attempts_per_photo == 3 and read.searches == {}
    with pytest.raises(g.GraphError, match="versão"):
        g.parse_graph({**old, "search": {}})  # 1.0.0 has no search


def test_a_second_hop_mosaic_joining_seeds_resolves_its_photo() -> None:
    """EPIC-055 Lote 5b (the AST-10 run of 15/12/2026): a mosaic at hop 2, the last
    resort, joins a photo recovered at hop 1 (r1) to seeds (s1, s2). The graph accepts it
    (checking.py), and the resolution must count its photo as recovered through it; it did
    not, so 03710 and 03711 stayed unresolved with a verified mosaic. A hop-2 mosaic of
    seeds only still resolves nothing: hop 2 leans on hop 1."""
    nodes = [node("s1", "accepted"), node("s2", "accepted"), node("r1", "rejected")]
    nodes += [node("d", "rejected")]
    edges = [seed("s1"), seed("s2"), intra("r1", "s1", "accepted", chosen=True)]
    mosaic = intra("d", "r1", "accepted", hop=2, mosaic=("s1", "s2"), chosen=True)
    found = g.resolve(nodes, [*edges, mosaic])
    assert found["d"] == {"status": "dependent", "via": "r1", "reason": None}
    seeds_only = intra("d", "s2", "accepted", hop=2, mosaic=("s1",), chosen=True)
    assert g.resolve(nodes, [*edges, seeds_only])["d"]["status"] == "unresolved"
