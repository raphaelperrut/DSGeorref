"""The heat map of a lot as a file of its packages (EPIC-038, ADR-094 D5)."""

from pathlib import Path

from dsgeorref.contexts.result_reporting.adapters.lot import inputs
from dsgeorref.contexts.result_reporting.adapters.lot.packaging import Item
from dsgeorref.contexts.result_reporting.domain.lot import heat
from dsgeorref.contexts.result_reporting.domain.lot.readme import Lot
from dsgeorref.contexts.result_reporting.domain.lot.review import Review

TEMPLATE = Path(__file__).with_name("heat.html")


def heat_map(final: Path, lot: Lot, review: Review) -> list[Item]:
    """Of the delivered photos; nothing when none of them was measured."""
    found = {p.name: inputs.deformation(final, p.name)
             for p in lot.photos if not review.refused(p.name)}  # fmt: skip
    html = heat.page(lot, found, TEMPLATE.read_text(encoding="utf-8"))
    return [] if html is None else [Item(heat.NAME, html.encode("utf-8"))]
