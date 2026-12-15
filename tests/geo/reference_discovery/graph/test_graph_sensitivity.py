"""EPIC-056 Lote 3 (ADR-066 D5 and D6, REQ-RMV-003): the sensitivity of a reference graph by
removal, and the split of a dependent whose verified attempts contradict each other.

s1 and s2 are seeds; d1 recovered through s1 (its only attempt) and d2 through d1 at hop 2;
d3 verified against s1 (chosen, the least error) and against s2; d4 through d3 at hop 2."""

from dataclasses import replace
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

REF = "external:cbers-teste"


def sha(text: str) -> str:
    return (text.encode().hex() * 64)[:64]


def node(node_id: str, verdict: str) -> g.Node:
    return g.Node(node_id, f"foto-{node_id}", sha(f"c-{node_id}"), sha(f"v-{node_id}"), verdict)


def seed(source: str) -> g.Edge:
    return g.Edge(f"{source}->ref", "seed", source, REF, "verified", "sgv_accepted", "sgv_accepted")


def intra(source: str, target: str, error: float, **kw: Any) -> g.Edge:
    evidence = g.Evidence(
        sha(f"c-{source}-{target}"), sha(f"v-{source}-{target}"), "accepted", error, 0.6, 0.5
    )
    return g.Edge(
        f"{source}--{target}", "intra", source, target, "verified", "sgv_accepted", None,
        evidence, **kw,
    )  # fmt: skip


NODES = [node(n, "accepted" if n.startswith("s") else "rejected") for n in
         ("s1", "s2", "d1", "d2", "d3", "d4")]  # fmt: skip
EDGES = [
    seed("s1"),
    seed("s2"),
    intra("d1", "s1", 15.0, chosen=True),
    intra("d2", "d1", 15.0, chosen=True, hop=2),
    intra("d3", "s1", 10.0, chosen=True),
    intra("d3", "s2", 20.0),
    intra("d4", "d3", 15.0, chosen=True, hop=2),
]
GRAPH = g.Graphish(NODES, EDGES, {}, {})
PROFILE = g.SensitivityProfile("sensibilidade-teste", "0.1.0", True, 50.0)


def test_bridge_articulation_leverage_removal_sensitivity_and_component_split() -> None:
    """REQ-RMV-003: articulations and bridges are found by removal, with their leverage; a
    dependent with another verified attempt chooses again and loses nothing; one whose
    attempts diverge beyond the profile is split off, and what leaned on it too."""
    found = g.analyse(GRAPH, {"d3": 80.0}, PROFILE)
    (only,) = found["components"].values()
    articulations = {a["node"]: (a["leverage"], a["losers"]) for a in only["articulations"]}
    assert articulations == {"s1": (2, ["d1", "d2"]), "d1": (1, ["d2"]), "d3": (1, ["d4"])}
    bridges = {b["edge_id"]: (b["losers"], b["single_support"]) for b in only["bridges"]}
    assert bridges == {
        "d1--s1": (["d1", "d2"], True),
        "d2--d1": (["d2"], True),
        "d4--d3": (["d4"], True),
    }  # d3--s1 is not a bridge: d3 chooses d3--s2 again
    assert only["alternatives"] == [{"dependent": "d3", "attempts": 2, "divergence_m": 80.0}]
    assert found["inconsistent"] == ["d3"]

    edges, diagnostics = g.split(GRAPH, found["inconsistent"])
    g.check_transition(EDGES, edges, redone=set())  # only verified → invalidated
    resolution = g.resolve(NODES, edges, diagnostics)
    assert resolution["d3"] == {"status": "unresolved", "via": None,
                                "reason": g.INCONSISTENT}  # fmt: skip
    assert resolution["d4"]["status"] == "unresolved"
    assert {k for k, v in resolution.items() if v["status"] != "unresolved"} == {
        "s1", "s2", "d1", "d2"
    }  # fmt: skip
    parts = {c.nodes for c in g.components(NODES, edges)}
    assert parts == {("d1", "d2", "s1"), ("s2",), ("d3",), ("d4",)}


def test_alternatives_within_the_limit_or_unmeasured_split_nothing() -> None:
    for spread in ({"d3": 30.0}, {"d3": None}, {}):
        assert g.analyse(GRAPH, spread, PROFILE)["inconsistent"] == []


def test_a_seed_whose_dependents_have_other_seeds_is_no_articulation() -> None:
    """s2 only backs an attempt d3 did not choose: removing it loses nothing."""
    assert g.without_photo(GRAPH, "s2") == set()
    assert g.without_edge(GRAPH, EDGES[4]) == set()
    gone = replace(EDGES[5], state="refused", reason="sgv_rejected")
    alone = g.Graphish(NODES, [*EDGES[:5], gone, EDGES[6]], {}, {})
    assert g.without_edge(alone, EDGES[4]) == {"d3", "d4"}
