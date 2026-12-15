"""EPIC-056 Lote 1 (ADR-066): the edges' state machine across versions of the graph (D1), the
invalidation through every photo an edge leans on (D4) and the lineage of camera poses and
reference rasters in reference-graph 1.3.0 (D2).

Strip: s1 and s2 are seeds; d1 recovered through s1 at hop 1; d2 through a mosaic of d1 and
s2 at hop 2; d3 refused against s2."""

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


def node(node_id: str, verdict: str, pose: str | None = None) -> g.Node:
    return g.Node(
        node_id, f"foto-{node_id}", sha(f"c-{node_id}"), sha(f"v-{node_id}"), verdict, None, pose
    )


def seed(source: str) -> g.Edge:
    return g.Edge(f"{source}->ref", "seed", source, REF, "verified", "sgv_accepted", "sgv_accepted")


def intra(source: str, target: str, verdict: str, **kw: Any) -> g.Edge:
    state = "verified" if verdict == "accepted" else "refused"
    evidence = g.Evidence(
        sha(f"c-{source}-{target}"), sha(f"v-{source}-{target}"), verdict, 15.0, 0.6, 0.5,
        sha(f"p-{source}-{target}"), sha(f"r-{target}"),
    )  # fmt: skip
    return g.Edge(
        f"{source}--{target}", "intra", source, target, state, f"sgv_{verdict}", None, evidence,
        **kw,
    )  # fmt: skip


NODES = [
    node("s1", "accepted", sha("pose-s1")),
    node("s2", "accepted", sha("pose-s2")),
    node("d1", "rejected"),
    node("d2", "rejected"),
    node("d3", "rejected"),
]
D1 = intra("d1", "s1", "accepted", chosen=True)
D2 = intra("d2", "d1", "accepted", chosen=True, hop=2, mosaic=("s2",))
D3 = intra("d3", "s2", "rejected")
EDGES = [seed("s1"), seed("s2"), D1, D2, D3]
PROFILE = g.GraphProfile(max_depth=2, mosaic=True)


def test_an_edge_of_a_photo_not_tried_again_only_stays_or_is_invalidated() -> None:
    """D1: kept as it was, or invalidated; for a photo the new attempt tried again,
    anything. A full new attempt (redone None) keeps nothing to compare."""
    g.check_transition(EDGES, EDGES, redone=set())
    gone = replace(D1, state="invalidated", reason="candidate_changed:s1")
    g.check_transition(EDGES, [seed("s1"), seed("s2"), gone, D2, D3], redone=set())
    refused_gone = replace(D3, state="invalidated", reason="pose_changed:s2")
    g.check_transition(EDGES, [*EDGES[:4], refused_gone], redone=set())
    again = replace(D3, state="verified", reason="sgv_accepted", chosen=True)
    g.check_transition(EDGES, [*EDGES[:4], again], redone={"d3"})
    g.check_transition(EDGES, [seed("s1")], redone=None)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda e: replace(e, state="verified", reason="sgv_accepted"), "refused → verified"),
        (lambda e: replace(e, evidence=replace(e.evidence, verdict_sha256=sha("x"))), "evidência"),
        (lambda e: replace(e, chosen=True), "escolha"),
    ],
)
def test_nothing_else_happens_to_an_edge_without_a_new_attempt(change: Any, message: str) -> None:
    with pytest.raises(g.GraphError, match=message):
        g.check_transition(EDGES, [*EDGES[:4], change(D3)], redone={"d1"})


def test_an_invalidated_edge_is_never_verified_again_nor_appears_nor_vanishes() -> None:
    gone = replace(D1, state="invalidated", reason="candidate_changed:s1")
    with pytest.raises(g.GraphError, match="invalidated → verified"):
        g.check_transition([*EDGES[:2], gone, D2, D3], EDGES, redone=set())
    with pytest.raises(g.GraphError, match="evidência nova"):
        g.check_transition(EDGES[:4], EDGES, redone=set())  # d3's edge appears
    with pytest.raises(g.GraphError, match="sumiu"):
        g.check_transition(EDGES, EDGES[:4], redone=set())


def test_the_invalidation_follows_every_photo_of_a_mosaic() -> None:
    """D4: s2 is only in d2's mosaic; when s2 changes, d2's edge falls too (it used to stay
    verified), and d3's, which leans on s2 directly."""
    found = g.invalidate(EDGES, {"s2": "verdict_changed"})
    states = {e.edge_id: (e.state, e.reason) for e in found if e.kind == "intra"}
    assert states["d2--d1"] == ("invalidated", "verdict_changed:s2")
    assert states["d3--s2"] == ("invalidated", "verdict_changed:s2")
    assert states["d1--s1"] == ("verified", "sgv_accepted")


def test_a_changed_pose_invalidates_like_a_changed_candidate() -> None:
    """D2: the pose recorded with the project is an input; a node without one is not
    affected by poses (a graph made before 1.3.0, or a photo without a pose)."""
    now = {n.node_id: (n.candidate_sha256, n.verdict_sha256, n.pose_sha256) for n in NODES}
    assert g.changed(NODES, now) == {}
    moved = {**now, "s1": (*now["s1"][:2], sha("another-pose"))}
    assert g.changed(NODES, moved) == {"s1": "pose_changed"}
    found = g.invalidate(EDGES, g.changed(NODES, moved))
    invalidated = {e.edge_id for e in found if e.state == "invalidated"}
    assert invalidated == {"s1->ref", "d1--s1", "d2--d1"}  # s1's own seed edge too
    old = {k: v[:2] for k, v in now.items()}  # a caller that knows no poses
    assert g.changed([replace(n, pose_sha256=None) for n in NODES], old) == {}


def _document() -> dict[str, Any]:
    head = {
        "graph_id": "grafo-teste",
        "created_at": "2026-12-15T00:00:00+00:00",
        "run": {
            "corpus_digest": sha("corpus"),
            "run_profile_sha256": sha("perfil"),
            "sgv_profile": {"profile_id": "sgv", "profile_version": "0.3.0", "sha256": sha("sgv")},
        },
        "previous": None,
    }
    searches = {
        "d1": (g.Candidate("s1", ("overlap",), None, 0.6, "tried"),),
        "d2": (
            g.Candidate("d1", ("overlap",), None, 0.6, "tried"),
            g.Candidate("s2", ("overlap",), None, 0.3, "tried"),
        ),
        "d3": (g.Candidate("s2", ("overlap",), None, 0.5, "tried"),),
    }
    return g.graph_document(head, PROFILE, NODES, EDGES, {}, searches)


def test_the_1_3_0_graph_follows_its_contract_and_keeps_the_lineage() -> None:
    document = _document()
    schema = json.loads((CONTRACT / "reference-graph.schema.json").read_text("utf-8"))
    jsonschema.validate(document, schema)
    assert document["schema_version"] == g.GRAPH_VERSION == "1.3.0"
    read = g.parse_graph(document)
    assert read.nodes == tuple(NODES) and read.edges == tuple(EDGES)
    example = json.loads((CONTRACT / "examples/reference-graph.example.json").read_text("utf-8"))
    jsonschema.validate(example, schema)
    g.parse_graph(example)


def test_a_1_3_0_graph_without_its_lineage_is_refused_and_a_1_2_0_one_is_read() -> None:
    document = _document()
    broken = json.loads(json.dumps(document))
    del broken["nodes"][0]["pose_sha256"]
    with pytest.raises(g.GraphError, match="faltam pose_sha256"):
        g.parse_graph(broken)
    older = json.loads(json.dumps(document))
    older["schema_version"] = "1.2.0"
    for raw in older["nodes"]:
        del raw["pose_sha256"]
    for raw in older["edges"]:
        if raw["evidence"]:
            del raw["evidence"]["pose_sha256"], raw["evidence"]["reference_sha256"]
    read = g.parse_graph(older)
    assert all(n.pose_sha256 is None for n in read.nodes)
    assert all(e.evidence is None or e.evidence.reference_sha256 is None for e in read.edges)
