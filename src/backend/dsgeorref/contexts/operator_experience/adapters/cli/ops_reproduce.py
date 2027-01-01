"""`ops lot-reproduce`: the photos of a package done again (EPIC-049 Lote 2, ADR-090 D5)."""

from importlib import import_module
from pathlib import Path
from typing import Any

REPRODUCE = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.reproducing"
REPRODUCE_AI = "dsgeorref_ai.contexts.ai_recovery.adapters.escalation.reproducing"
REPRODUCE_OPTIONS = ("photos", "scenes", "out", "photo", "delivered", "dem", "keep", "profile")


def reproduce(mod: Any, a: Any) -> tuple[dict[str, Any], int]:
    """The AI is only loaded when the points are to be found again (EPIC-049)."""
    options = {name: getattr(a, name) for name in REPRODUCE_OPTIONS}
    if a.matching:
        packs = [Path(p) for p in a.pack_dir or ()]
        options["matcher"] = import_module(REPRODUCE_AI).matcher_of(packs)
    found: tuple[dict[str, Any], int] = mod.reproduce_file(Path(a.package), options)
    return found


def reproduce_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("package", help=m("arg.redo_package"))
    leaf.add_argument("--photos", nargs="+", required=True, help=m("arg.redo_photos"))
    leaf.add_argument("--out", required=True, help=m("arg.redo_out"))
    leaf.add_argument("--photo", action="append", help=m("arg.redo_photo"))
    leaf.add_argument("--delivered", help=m("arg.redo_delivered"))
    leaf.add_argument("--dem", help=m("arg.redo_dem"))
    leaf.add_argument("--matching", action="store_true", help=m("arg.redo_matching"))
    leaf.add_argument("--scenes", nargs="+", help=m("arg.redo_scenes"))
    leaf.add_argument("--pack-dir", nargs="+", help=m("arg.redo_packs"))
    leaf.add_argument("--profile", help=m("arg.redo_profile"))
    leaf.add_argument("--keep", action="store_true", help=m("arg.redo_keep"))
