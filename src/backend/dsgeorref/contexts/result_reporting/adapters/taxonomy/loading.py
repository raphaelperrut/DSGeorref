"""Reads the official failure taxonomy (EPIC-030): `infra/diagnostics/failure-taxonomy.json`,
parsed fail-closed. Other contexts read it through here (Published Language of BC-012)."""

import json
from functools import cache
from pathlib import Path

from ...domain.taxonomy import Taxonomy, TaxonomyError, parse_taxonomy

OFFICIAL = Path(__file__).resolve().parents[7] / "infra/diagnostics/failure-taxonomy.json"


def load_taxonomy(path: Path = OFFICIAL) -> Taxonomy:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise TaxonomyError(f"taxonomia ilegível: {path.name}") from error
    return parse_taxonomy(document)


@cache
def official_taxonomy() -> Taxonomy:
    """The official taxonomy, read once per process."""
    return load_taxonomy()
