"""The verified reference graph (EPIC-053, ADR-063, BC-005): seeds, intra edges with direct
evidence and the dependent's own SGV, components (anchored, unanchored, isolated), the
dependents' choice and invalidation; the budgeted neighbour search, hops and mosaics
(EPIC-055, ADR-065); the edges' state machine across versions and the lineage of poses and
reference rasters, and the graph's sensitivity: articulations, bridges, alternatives and the
split of contradicting dependents (EPIC-056, ADR-066)."""

from .components import Component, choose, components, resolve
from .document import GRAPH_VERSION, ReferenceGraph, graph_document, parse_graph
from .errors import GraphError
from .invalidation import changed, invalidate
from .lifecycle import TRANSITIONS, check_transition
from .model import (
    EXTERNAL,
    KINDS,
    SEARCH_STATES,
    SEED_ORIGINS,
    SOURCES,
    STATES,
    Approval,
    Candidate,
    Edge,
    Evidence,
    GraphProfile,
    Node,
)
from .search import check_searches, plan, ranked, retrieval_recall, summary
from .sensitivity import (
    INCONSISTENT,
    Graphish,
    SensitivityProfile,
    analyse,
    split,
    without_edge,
    without_photo,
)

__all__ = [
    "EXTERNAL",
    "GRAPH_VERSION",
    "INCONSISTENT",
    "KINDS",
    "SEARCH_STATES",
    "SEED_ORIGINS",
    "SOURCES",
    "STATES",
    "TRANSITIONS",
    "Approval",
    "Candidate",
    "Component",
    "Edge",
    "Evidence",
    "GraphError",
    "GraphProfile",
    "Graphish",
    "Node",
    "ReferenceGraph",
    "SensitivityProfile",
    "analyse",
    "changed",
    "check_searches",
    "check_transition",
    "choose",
    "components",
    "graph_document",
    "invalidate",
    "parse_graph",
    "plan",
    "ranked",
    "resolve",
    "retrieval_recall",
    "split",
    "summary",
    "without_edge",
    "without_photo",
]
