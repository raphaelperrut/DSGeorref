"""The verified reference graph (EPIC-053, ADR-063, BC-005): seeds, intra edges with direct
evidence and the dependent's own SGV, components (anchored, unanchored, isolated), the
dependents' choice and invalidation; the budgeted neighbour search, hops and mosaics
(EPIC-055, ADR-065); the edges' state machine across versions and the lineage of poses and
reference rasters (EPIC-056, ADR-066)."""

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

__all__ = [
    "EXTERNAL",
    "GRAPH_VERSION",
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
    "Node",
    "ReferenceGraph",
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
    "summary",
]
