"""EPIC-053 Lote 1: the verified reference graph (ADR-063, REQ-REF-001).

Three disjoint strips of a synthetic run:
- A: a1 and a2 accepted (seeds); a3 failed directly and was tried against both (both of
  its own SGV verdicts accept, through a1 with less transfer error); a4 was tried against a2
  and its own SGV rejected the result;
- B: b1 reviewable, approved by a person as a reference; b2 recovered through it; b3 had no
  candidate at all;
- C: c1 and c2 reviewable without approval: no seed, nothing to lean on.
"""

import json
from dataclasses import replace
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


def node(node_id: str, verdict: str | None, approval: g.Approval | None = None) -> g.Node:
    candidate = None if verdict is None else sha(f"c-{node_id}")
    judged = None if verdict is None else sha(f"v-{node_id}")
    return g.Node(node_id, f"foto-{node_id}", candidate, judged, verdict, approval)


def intra(
    source: str,
    target: str,
    verdict: str,
    transfer: float,
    coverage: float,
    *,
    chosen: bool = False,
) -> g.Edge:
    state = "verified" if verdict == "accepted" else "refused"
    reason = "sgv_accepted" if state == "verified" else f"sgv_{verdict}"
    evidence = g.Evidence(
        sha(f"c-{source}-{target}"), sha(f"v-{source}-{target}"), verdict, transfer, coverage, 0.5
    )
    return g.Edge(
        f"{source}->{target}", "intra", source, target, state, reason, None, evidence, chosen
    )


def seed(source: str, origin: str = "sgv_accepted") -> g.Edge:
    return g.Edge(f"{source}->ref", "seed", source, REF, "verified", origin, origin)


APPROVAL = g.Approval("raphaelperrut", "preciosismo do SGV na borda", "2026-12-13", sha("v-b1"))
NODES = (
    node("a1", "accepted"),
    node("a2", "accepted"),
    node("a3", "rejected"),
    node("a4", "rejected"),
    node("b1", "reviewable", APPROVAL),
    node("b2", "reviewable"),
    node("b3", None),
    node("c1", "reviewable"),
    node("c2", "reviewable"),
)
DIAGNOSTICS = {"b3": "no_candidate", "c1": "no_seed_neighbour", "c2": "no_seed_neighbour"}


def edges() -> list[g.Edge]:
    a3 = [intra("a3", "a1", "accepted", 12.0, 0.6), intra("a3", "a2", "accepted", 18.0, 0.9)]
    best = g.choose(a3)
    assert best is not None
    a3 = [replace(e, chosen=e is best) for e in a3]
    return [
        seed("a1"),
        seed("a2"),
        *a3,
        intra("a4", "a2", "rejected", 95.0, 0.3),
        seed("b1", "owner_approved"),
        intra("b2", "b1", "accepted", 20.0, 0.7, chosen=True),
    ]


HEAD = {
    "graph_id": "grafo-teste-1",
    "created_at": "2026-12-13T18:00:00+00:00",
    "run": {
        "corpus_digest": sha("corpus"),
        "run_profile_sha256": sha("perfil"),
        "sgv_profile": {
            "profile_id": "sgv-aerofoto-historica",
            "profile_version": "0.3.0",
            "sha256": sha("sgv"),
        },
    },
    "previous": None,
}


def document() -> dict[str, Any]:
    return g.graph_document(HEAD, g.GraphProfile(), NODES, edges(), DIAGNOSTICS)


def test_disjoint_components_no_forced_edge_per_image_sgv() -> None:
    """REQ-REF-001: a photo is georeferenced only by its own accepted homography (a seed) or
    by a verified intra edge, with direct evidence and its own SGV's acceptance, to a seed;
    disjoint strips stay separate components; a component without a seed is never
    georeferenced, and a neighbour's acceptance never stands in for the dependent's SGV."""
    built = g.parse_graph(document())
    found = built.resolution
    assert found["a1"]["status"] == found["a2"]["status"] == found["b1"]["status"] == "seed"
    assert found["a3"] == {"status": "dependent", "via": "a1", "reason": None}
    assert found["b2"] == {"status": "dependent", "via": "b1", "reason": None}
    assert found["a4"] == {"status": "unresolved", "via": None, "reason": "all_neighbours_refused"}
    assert found["b3"]["reason"] == "no_candidate"
    assert found["c1"]["status"] == found["c2"]["status"] == "unresolved"
    groups = {c.nodes: c.status for c in built.components}
    assert groups[("a1", "a2", "a3")] == "anchored"  # a3's attempts join both seeds
    assert groups[("b1", "b2")] == "anchored"
    assert groups[("a4",)] == groups[("b3",)] == groups[("c1",)] == "isolated"
    strips = {n: n[0] for n in found}
    for edge in built.edges:
        if edge.kind == "intra":
            assert strips[edge.source] == strips[edge.target]  # nothing joins disjoint strips
    linked = [g.Edge("c2->c1", "intra", "c2", "c1", "verified", "x", None, edges()[2].evidence)]
    unanchored = g.components(NODES, linked)
    assert next(c for c in unanchored if "c1" in c.nodes).status == "unanchored"
    assert g.resolve(NODES, linked)["c2"]["status"] == "unresolved"  # never forced


def test_the_dependent_keeps_its_best_own_result_not_its_neighbours() -> None:
    """D4: every eligible neighbour is tried against the dependent; the dependent's own SGV
    result decides (least transfer error on the reference, then most coverage), whatever the
    neighbours' own quality."""
    tried = [intra("x", "n1", "accepted", 25.0, 0.95), intra("x", "n2", "accepted", 14.0, 0.40)]
    assert g.choose(tried) is tried[1]
    tied = [intra("x", "n1", "accepted", 14.0, 0.5), intra("x", "n2", "accepted", 14.0, 0.8)]
    assert g.choose(tied) is tied[1]
    assert g.choose([intra("x", "n1", "rejected", 5.0, 1.0)]) is None


def test_the_document_follows_its_contract_and_the_example() -> None:
    made = document()
    jsonschema.validate(made, json.loads((CONTRACT / "reference-graph.schema.json").read_text()))
    example = json.loads((CONTRACT / "examples/reference-graph.example.json").read_text())
    assert example == made
    assert made["edges"][3]["chosen"] is False and made["edges"][2]["chosen"] is True


def _broken(change: Any) -> dict[str, Any]:
    made = document()
    change(made)
    return made


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["nodes"][4].update(approval=None), "não pode ser referência"),
        (lambda d: d["edges"][6].update(target="b3"), "não é seed"),
        (lambda d: d["edges"][4].update(chosen=True), "escolhida sem estar verificada"),
        (lambda d: d["edges"][2]["evidence"].update(verdict="reviewable"), "sem aceite"),
        (lambda d: d["edges"][3].update(chosen=True), "mais de uma escolha"),
        (lambda d: d["edges"][0].update(target="a2"), "seed aponta"),
        (lambda d: d["components"].pop(), "não conferem"),
        (lambda d: d.update(schema_version="2.0.0"), "versão"),
        (lambda d: d["profile"].update(max_depth=3), "max_depth"),
    ],
)
def test_a_graph_that_does_not_hold_together_is_refused(change: Any, message: str) -> None:
    with pytest.raises(g.GraphError, match=message):
        g.parse_graph(_broken(change))


def test_a_changed_input_invalidates_the_photo_and_its_dependents() -> None:
    """ADR-063: a1's verdict changed; its seed edge and a3's edge through it are
    invalidated (nothing deleted), a3 is no longer resolved, a2's strip is untouched."""
    current = {n.node_id: (n.candidate_sha256, n.verdict_sha256) for n in NODES}
    current["a1"] = (current["a1"][0], sha("outro veredito"))
    reasons = g.changed(NODES, current)
    assert reasons == {"a1": "verdict_changed"}
    after = g.invalidate(edges(), reasons)
    states = {e.edge_id: (e.state, e.reason) for e in after}
    assert states["a1->ref"] == ("invalidated", "verdict_changed:a1")
    assert states["a3->a1"] == ("invalidated", "verdict_changed:a1")
    assert states["a3->a2"][0] == "verified" and states["a2->ref"][0] == "verified"
    assert states["b2->b1"][0] == "verified"
    found = g.resolve(NODES, after)
    assert found["a3"]["reason"] == "invalidated" and found["a1"]["status"] == "unresolved"
    chained = g.invalidate(
        [
            seed("s"),
            intra("d", "s", "accepted", 1, 1, chosen=True),
            intra("e", "d", "accepted", 1, 1, chosen=True),
        ],
        {"s": "candidate_changed"},
    )
    assert [e.state for e in chained] == ["invalidated"] * 3  # down the graph
    tried = [seed("s"), seed("t"), intra("d", "s", "accepted", 1, 1, chosen=True)]
    tried.append(intra("d", "t", "accepted", 2, 1))
    kept = g.invalidate(tried, {"s": "candidate_changed"})
    assert [e.state for e in kept] == ["invalidated", "verified", "invalidated", "verified"]
