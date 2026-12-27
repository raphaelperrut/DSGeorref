"""Where a person says the photos are, as the search takes it (EPIC-033)."""

import pytest
from dsgeorref_geo.contexts.reference_discovery.adapters.told_places import region_of


@pytest.mark.parametrize(
    ("typed", "label", "sheet"),
    (
        # the two lots whose sheet the national search found
        ("Piracanjuba, GO", "Piracanjuba, GO", "2336"),
        ("campo grande ms", "Campo Grande, MS", "2551"),
        ("piracanjuba", "Piracanjuba, GO", "2336"),
        ("2336", "MI 2336", "2336"),
        ("mi-2336", "MI 2336", "2336"),
        ("SE.22-X-B-V", "MI 2297", "2297"),
    ),
)
def test_a_place_is_one_sheet_to_search_around(typed, label, sheet):
    found = region_of(typed)
    assert (found.label, found.sheets, found.others) == (label, (sheet,), ())


def test_a_name_of_many_places_or_of_none_is_not_guessed():
    many = region_of("Santa Luzia")
    assert many.sheets == () and {"Santa Luzia, MG", "Santa Luzia, MA"} <= set(many.others)
    assert region_of("piracanj").others == ("Piracanjuba, GO",)
    for nothing in ("Atlântida Perdida", "9999", "", "xy"):
        found = region_of(nothing)
        assert found.sheets == () and found.others == ()
