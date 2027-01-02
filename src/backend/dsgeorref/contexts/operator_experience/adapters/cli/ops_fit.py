"""`ops lot-preflight`: does the lot fit, before anything is made (EPIC-103, ADR-077 D1)."""

from importlib import import_module
from pathlib import Path
from typing import Any

from .ops_scenes import STOCK

FIT_OPTIONS = (
    *("profile", "search", "analysis", "scenes", "cascade"),
    *("positions", "gsd_m", "reserve_gb", "out"),
)


def fits(mod: Any, a: Any) -> tuple[dict[str, Any], int]:
    """The scenes other lots downloaded are not asked of the disk again (EPIC-061)."""
    options = {name: getattr(a, name) for name in FIT_OPTIONS}
    if a.store and a.positions:
        options["grounds"] = import_module(STOCK).grounds(Path(a.store))
    found: tuple[dict[str, Any], int] = mod.preflight_file(Path(a.photos), options)
    return found


def fit_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("photos", help=m("arg.fit_photos"))
    leaf.add_argument("--profile", required=True, help=m("arg.fit_profile"))
    for name in ("search", "analysis", "scenes", "cascade"):
        leaf.add_argument(f"--{name}", help=m(f"arg.fit_{name}"))
    leaf.add_argument("--positions", help=m("arg.fit_positions"))
    leaf.add_argument("--store", help=m("arg.store_folder"))
    leaf.add_argument("--gsd-m", type=float, help=m("arg.fit_gsd"))
    leaf.add_argument("--reserve-gb", type=float, help=m("arg.fit_reserve"))
    leaf.add_argument("--out", help=m("arg.fit_out"))
