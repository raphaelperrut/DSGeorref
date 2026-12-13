"""The verified reference graph (EPIC-053, ADR-063, BC-005): seeds, intra edges with direct
evidence and the dependent's own SGV, components (anchored, unanchored, isolated), the
dependents' choice and invalidation."""

from .components import Component, choose, components, resolve
from .document import GRAPH_VERSION, ReferenceGraph, graph_document, parse_graph
from .errors import GraphError
from .invalidation import changed, invalidate
from .model import (
    EXTERNAL,
    KINDS,
    SEED_ORIGINS,
    STATES,
    Approval,
    Edge,
    Evidence,
    GraphProfile,
    Node,
)

__all__ = [
    "EXTERNAL",
    "GRAPH_VERSION",
    "KINDS",
    "SEED_ORIGINS",
    "STATES",
    "Approval",
    "Component",
    "Edge",
    "Evidence",
    "GraphError",
    "GraphProfile",
    "Node",
    "ReferenceGraph",
    "changed",
    "choose",
    "components",
    "graph_document",
    "invalidate",
    "parse_graph",
    "resolve",
]
