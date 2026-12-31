"""How the documents on disk stand before this version of the system (EPIC-105, ADR-088).

The list is the registry the repository has, read once. Nothing here is written.
"""

import json
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

from dsgeorref.contexts.artifact_provenance.domain.formats import (
    NEWER,
    READABLE,
    REFUSED,
    FormatRegistry,
    parse_registry,
)

ROOT = Path(__file__).resolve().parents[6]
REGISTRY = (
    ROOT / "contracts/contexts/artifact_provenance/dat/registro-de-formatos/format-registry.json"
)
WORST = (REFUSED, NEWER, READABLE)


@lru_cache(maxsize=1)
def registry() -> FormatRegistry:
    return parse_registry(json.loads(REGISTRY.read_text(encoding="utf-8")))


def standing(name: str, document: Any) -> str:
    """`readable`, `newer` or `refused`: the document, as one of the format `name`."""
    version = document.get("schema_version") if isinstance(document, dict) else None
    return registry().standing(name, version)


def worst(found: Iterable[str]) -> str:
    """Of many documents that are shown together, the one that opens least."""
    return min(found, key=WORST.index, default=READABLE)
