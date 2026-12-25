"""A large mosaic that bent is put right by its groups (EPIC-101, ADR-075 D13)."""

from dsgeorref_geo.contexts.relative_mosaic.domain.locating import (
    Hypothesis,
    Position,
    agreed,
    apart_m,
)
from dsgeorref_geo.contexts.relative_mosaic.domain.straightening import (
    held_by_parts,
    straightened,
)

TRUE = {f"p{n}": (-54.6 + 0.03 * (n % 3), -20.6 + 0.02 * n) for n in range(30)}


def _bent(photo: str, metres: float = 3400.0) -> Position:
    """Right in the middle of the lot, `metres` off at its ends."""
    x, y = TRUE[photo]
    return x, y + metres / 110_574.0 * ((y + 20.31) / 0.29) ** 2


def _part(name: str, first: int, last: int, off: float = 0.0) -> Hypothesis:
    photos = {f"p{n}": (TRUE[f"p{n}"][0], TRUE[f"p{n}"][1] + off) for n in range(first, last)}
    return Hypothesis(name, "2551", 200, photos)


def test_the_groups_put_a_bent_mosaic_right() -> None:
    whole = Hypothesis("componente-1", "2551", 112, {p: _bent(p) for p in TRUE})
    parts = [_part("grupo-1", 0, 12), _part("grupo-2", 9, 24)]
    every = [whole, *parts]
    found = agreed(every, ["grupo-1", "grupo-2", "grupo-3", "grupo-4"], "componente-1", 2000)
    assert {h.group for h in found} == {"grupo-1", "grupo-2"}  # the whole one is 3.4 km off
    held = held_by_parts(every, "componente-1", found, 6000)
    assert held[0].group == "componente-1" and len(held) == 3
    worst = max(apart_m(held[0].positions[p], TRUE[p]) for p in TRUE)
    assert worst < max(apart_m(whole.positions[p], TRUE[p]) for p in TRUE) / 3  # p29 too
    assert held_by_parts(every, "componente-1", found, 1000) == found  # too far: left out


def test_two_groups_elsewhere_do_not_settle_a_large_lot() -> None:
    whole = Hypothesis("componente-1", "0001", 112, {p: _bent(p) for p in TRUE})
    parts = [_part("grupo-1", 0, 12, 5.0), _part("grupo-2", 9, 24, 5.0)]
    names = ["grupo-1", "grupo-2", "grupo-3", "grupo-4"]
    assert agreed([whole, *parts], names, "componente-1", 2000) == []


def test_few_photos_in_common_only_move_the_mosaic() -> None:
    whole = Hypothesis("w", "2551", 50, {p: (x + 0.01, y) for p, (x, y) in TRUE.items()})
    moved = straightened(whole, [_part("grupo-1", 0, 2)])
    assert max(apart_m(moved.positions[p], TRUE[p]) for p in TRUE) < 1
    assert straightened(whole, []) == whole
