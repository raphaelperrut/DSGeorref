"""`dsgeorref ops lot-results` (EPIC-057 Lote 2, ADR-067, REQ-BAT-001): the lot result by
component.

MANIFEST --results FILE (georef-results) --candidates DIR --verdicts DIR --out DIR [--graph
DIR] [--components FILE|DIR] [--project FILE] [--lot-id ID]. The geo side gathers what it
knows of each photo (graph, provisional component, product by the project's rule, probable
area); the result is built on the BC-012 side and written as `lot-results.json`,
`lot-results.csv` and `lot-results.gpkg` (layers `componentes` and `fotos`, coloured by
state); with `--previous` (an earlier lot result, Lote 3) it says what changed since it.
`lot-retry` (Lote 3) picks the photos to try again and how (adapters/lot/retry.py).
Prints the lot, its components that are not resolved and the commands to try next,
with the run's folders in place of the placeholders. Exit 0 succeeded, 3 partially succeeded
or failed (written), 1 unusable input (nothing written)."""

from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from dsgeorref.contexts.result_reporting.adapters.lot import command as lc

LOT_VIEW = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_view"
CHOOSER = "dsgeorref_geo.contexts.georeferencing.adapters.camera.choosing"
UNUSABLE, PARTIAL = 1, 3


def _places(a: Any) -> dict[str, str]:
    given = {
        "<MANIFESTO>": a.manifest,
        "<CANDIDATOS>": a.candidates,
        "<VEREDITOS>": a.verdicts,
        "<GRAFO>": a.graph,
        "<COMPONENTES>": a.components,
        "<PROJETO>": a.project,
    }
    return {k: str(v) for k, v in given.items() if v}


def _lot(mod: Any, a: Any) -> tuple[dict[str, Any], int]:
    out = Path(a.out)
    head = {
        "lot_id": a.lot_id or out.name,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    places = _places(a)
    try:
        accepted = {e["attempt"] for e in lc.read_results(Path(a.results))
                    if e["status"] == "accepted"}  # fmt: skip
        chooser = import_module(CHOOSER).ProductChooser(Path(a.project)) if a.project else None
        options = {
            "graph": Path(a.graph) if a.graph else None,
            "components": Path(a.components) if a.components else None,
            "chooser": chooser,
        }
        folders = (Path(a.candidates), Path(a.verdicts))
        view = mod.gather(Path(a.manifest), folders, options, accepted)
        previous = Path(a.previous) if a.previous else None
        document = lc.lot_document(Path(a.results), view, head, previous)
        files = lc.write(out, document, places)
        crs = mod.geopackage(document, view, out / "lot-results.gpkg")
    except (ValueError, KeyError, TypeError, OSError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    found = lc.report(document, places)
    found |= {"files": [*files, *(["lot-results.gpkg"] if crs else [])], "crs": crs}
    return found, 0 if document["status"] == "succeeded" else PARTIAL


RETRY = "dsgeorref.contexts.result_reporting.adapters.lot.retry"
MANIFEST = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_manifest"
README = "dsgeorref.contexts.result_reporting.adapters.lot.readme"
NEIGHBOURS = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_neighbours"
AGAIN = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_again"
REFERENCES = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_references"
PREFLIGHT = "dsgeorref_geo.contexts.relative_mosaic.adapters.preflight_command"
INVENTORY = "dsgeorref_geo.contexts.relative_mosaic.adapters.inventory_command"
CLEAN = "dsgeorref_geo.contexts.relative_mosaic.adapters.cleaning_command"
CLEAN_OPTIONS = (
    *("profile", "analysis", "recomputable", "kind", "keep"),
    *("free_gb", "preview", "accept", "out", "idle_min"),
)
FIT_OPTIONS = (
    *("profile", "search", "analysis", "scenes", "cascade"),
    *("positions", "gsd_m", "reserve_gb", "out"),
)
PACKAGE = "dsgeorref.contexts.result_reporting.adapters.lot.package"
PREVIEWS = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_previews"
LABEL = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_label"
PACKAGE_OPTIONS = (
    *("cascade", "modelpacks", "info", "positions", "lot_id", "mosaic", "manifests"),
    *("profile", "out", "package", "used", "revision", "reserve_gb", "max_mb"),
    *("photos", "root", "folder_name", "review"),
)


def _package(mod: Any, a: Any) -> tuple[dict[str, Any], int]:
    """The geo side draws the small pictures; the packages are made on the BC-012 side."""
    options = {name: getattr(a, name) for name in PACKAGE_OPTIONS}
    failed: list[str] = []
    final = Path(a.final)
    try:
        profile = mod.profile_of(options)
        rows = [r for r in profile["packages"] if not a.package or r["id"] in a.package]
        parts = {part for r in rows for part in r["parts"]}
        with TemporaryDirectory(prefix="dsgeorref-pacotes-") as folder:
            if "previews" in parts:
                options["previews"] = Path(folder) / "fotos"
                failed = import_module(PREVIEWS).previews(
                    final, options["previews"], **profile["preview"]
                )
            if "label" in parts:
                options["label"], problem = _label(
                    final, Path(folder), a.title or a.lot_id or "", a.review
                )
                failed += problem
            report, code = mod.package_file(final, options)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error!r}"]}, UNUSABLE
    return report | {"without_preview": failed}, code


def _label(
    final: Path, folder: Path, title: str, review: str | None
) -> tuple[Path | None, list[str]]:
    """The label is an extra: the delivery goes out without it when it cannot be drawn."""
    drawn = folder / "etiqueta"
    try:
        import_module(LABEL).label(final, drawn, title, review and Path(review))
    except Exception as error:  # of the raster library too, which is not this side's
        return None, [f"etiqueta: {type(error).__name__}: {error}"]
    return drawn, []


BACKDROP = "dsgeorref_geo.contexts.reference_discovery.adapters.backdrop"
LOT_MODULES = {
    "lot-backdrop": BACKDROP,
    "lot-package": PACKAGE,
    "lot-preflight": PREFLIGHT,
    "lot-inventory": INVENTORY,
    "lot-clean": CLEAN,
    "lot-results": LOT_VIEW,
    "lot-retry": RETRY,
    "lot-manifest": MANIFEST,
    "lot-readme": README,
    "lot-references": REFERENCES,
    "lot-neighbours": NEIGHBOURS,
    "lot-look-again": AGAIN,
}
LOT_CALLS: dict[str, Any] = {
    "lot-backdrop": lambda mod, a: mod.backdrop_file(  # EPIC-032
        {"bounds": a.bounds, "raster": a.raster, "out": a.out, "longest_px": a.longest_px}
    ),
    "lot-package": _package,  # EPIC-102
    "lot-preflight": lambda mod, a: mod.preflight_file(  # EPIC-103
        Path(a.photos), {name: getattr(a, name) for name in FIT_OPTIONS}
    ),
    "lot-clean": lambda mod, a: mod.clean_file(
        Path(a.folder), {name: getattr(a, name) for name in CLEAN_OPTIONS}
    ),
    "lot-inventory": lambda mod, a: mod.inventory_file(
        Path(a.folder), {"profile": a.profile, "out": a.out, "analysis": a.analysis}
    ),
    "lot-readme": lambda mod, a: mod.readme_file(  # EPIC-101
        Path(a.final),
        {
            "cascade": a.cascade,
            "manifests": a.manifest,
            "out": a.out,
            "page": a.page,
            "positions": a.positions,
            "modelpacks": a.modelpack,
            "info": a.info,
            "lot_id": a.lot_id,
            "history": a.history,
            "mosaic": a.mosaic,
            "mosaic_verdict": a.mosaic_verdict,
        },
    ),
    "lot-results": _lot,
    "lot-retry": lambda mod, a: mod.retry_file(  # EPIC-057 Lote 3
        Path(a.lot),
        {"components": a.component, "states": a.state, "reasons": a.reason, "graph": a.graph},
    ),
    "lot-manifest": lambda mod, a: mod.lot_manifest_file(  # operational lot (manifest 1.2.0)
        [Path(p) for p in a.photos],
        {
            "root": a.root,
            "references": a.reference,
            "decade": a.decade,
            "out": a.out,
            "lot_id": a.lot_id,
            "gsd_m": a.gsd_m,
            "window_km": a.window_km,
            "hints": a.hint,
            "anchor": a.anchor,
            "anchor_candidate": a.anchor_candidate,
            "mosaic": a.mosaic,
            "positions": a.positions,
        },
    ),
    "lot-neighbours": lambda mod, a: mod.neighbours_file(  # EPIC-101
        Path(a.manifest),
        {"check": a.check, "final": a.final, "out": a.out, "root": a.root, "env": a.env},
    ),
    "lot-look-again": lambda mod, a: mod.again_file(  # EPIC-099
        [Path(m) for m in a.manifests],
        {"adjusted": a.adjusted, "check": a.check, "out": a.out, "root": a.root, "env": a.env},
    ),
    "lot-references": lambda mod, a: mod.references_file(  # EPIC-101
        Path(a.positions),
        {
            "decade": a.decade,
            "profile": a.profile,
            "catalogues": a.catalogues,
            "policy": a.policy,
            "acquisition_policy": a.acquisition_policy,
            "out": a.out,
            "lot_id": a.lot_id,
            "photo_km": a.photo_km,
            "months": a.months,
            "parallel": a.parallel,
            "tries": a.tries,
        },
    ),
}


def _manifest_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("photos", nargs="+", help=m("arg.lotm_photos"))
    leaf.add_argument("--reference", action="append", required=True, help=m("arg.lotm_reference"))
    leaf.add_argument("--root", required=True, help=m("arg.lotm_root"))
    leaf.add_argument("--decade", type=int, required=True, help=m("arg.lotm_decade"))
    leaf.add_argument("--out", required=True, help=m("arg.lotm_out"))
    leaf.add_argument("--lot-id", help=m("arg.lot_id"))
    leaf.add_argument("--gsd-m", type=float, default=2.54, help=m("arg.lotm_gsd"))
    leaf.add_argument("--window-km", type=float, default=22.0, help=m("arg.lotm_window"))
    leaf.add_argument("--hint", action="append", help=m("arg.lotm_hint"))
    leaf.add_argument("--positions", help=m("arg.lotm_positions"))
    leaf.add_argument("--anchor", help=m("arg.lotm_anchor"))
    leaf.add_argument("--anchor-candidate", help=m("arg.lotm_anchor_candidate"))
    leaf.add_argument("--mosaic", help=m("arg.lotm_mosaic"))


def _references_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("positions", help=m("arg.lotm_positions"))
    leaf.add_argument("--decade", type=int, required=True, help=m("arg.lotm_decade"))
    leaf.add_argument("--profile", required=True, help=m("arg.scene_profile"))
    leaf.add_argument("--catalogues", required=True, help=m("arg.scene_catalogues"))
    leaf.add_argument("--policy", required=True, help=m("arg.scene_policy"))
    leaf.add_argument("--acquisition-policy", required=True, help=m("arg.acquisition_policy"))
    leaf.add_argument("--out", required=True, help=m("arg.lotr_out"))
    leaf.add_argument("--lot-id", help=m("arg.lot_id"))
    leaf.add_argument("--photo-km", type=float, default=16.0, help=m("arg.lotr_photo_km"))
    leaf.add_argument("--months", nargs=2, type=int, help=m("arg.lotr_months"))
    leaf.add_argument("--parallel", type=int, default=3, help=m("arg.lotr_parallel"))
    leaf.add_argument("--tries", type=int, default=3, help=m("arg.lotr_tries"))


def _again_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("manifests", nargs="+", help=m("arg.lota_manifests"))
    leaf.add_argument("--adjusted", required=True, help=m("arg.lota_adjusted"))
    leaf.add_argument("--check", required=True, help=m("arg.neighbour_check"))
    leaf.add_argument("--out", required=True, help=m("arg.lota_out"))
    leaf.add_argument("--root", help=m("arg.corpus_root"))


def _fit_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("photos", help=m("arg.fit_photos"))
    leaf.add_argument("--profile", required=True, help=m("arg.fit_profile"))
    for name in ("search", "analysis", "scenes", "cascade"):
        leaf.add_argument(f"--{name}", help=m(f"arg.fit_{name}"))
    leaf.add_argument("--positions", help=m("arg.fit_positions"))
    leaf.add_argument("--gsd-m", type=float, help=m("arg.fit_gsd"))
    leaf.add_argument("--reserve-gb", type=float, help=m("arg.fit_reserve"))
    leaf.add_argument("--out", help=m("arg.fit_out"))


def _inventory_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("folder", help=m("arg.keep_folder"))
    leaf.add_argument("--profile", required=True, help=m("arg.keep_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.keep_out"))
    leaf.add_argument("--analysis", help=m("arg.keep_analysis"))


def _clean_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("folder", help=m("arg.keep_folder"))
    leaf.add_argument("--profile", required=True, help=m("arg.keep_profile"))
    step = leaf.add_mutually_exclusive_group(required=True)
    step.add_argument("--preview", help=m("arg.clean_preview"))
    step.add_argument("--accept", help=m("arg.clean_accept"))
    leaf.add_argument("--analysis", help=m("arg.keep_analysis"))
    leaf.add_argument("--recomputable", action="store_true", help=m("arg.clean_recomputable"))
    leaf.add_argument("--kind", action="append", help=m("arg.clean_kind"))
    leaf.add_argument("--keep", action="append", help=m("arg.clean_keep"))
    leaf.add_argument("--free-gb", type=float, help=m("arg.clean_free"))
    leaf.add_argument("--out", help=m("arg.clean_out"))
    leaf.add_argument("--idle-min", type=float, help=m("arg.clean_idle"))


def _readme_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("final", help=m("arg.readme_final"))
    leaf.add_argument("--cascade", required=True, help=m("arg.readme_cascade"))
    leaf.add_argument("--manifest", action="append", required=True,
                      help=m("arg.readme_manifest"))  # fmt: skip
    leaf.add_argument("--out", required=True, help=m("arg.readme_out"))
    leaf.add_argument("--modelpack", action="append", help=m("arg.triage_modelpack"))
    leaf.add_argument("--page", help=m("arg.readme_page"))
    leaf.add_argument("--positions", help=m("arg.readme_positions"))
    leaf.add_argument("--info", help=m("arg.readme_info"))
    leaf.add_argument("--history", help=m("arg.readme_history"))
    leaf.add_argument("--mosaic", help=m("arg.readme_mosaic"))
    leaf.add_argument("--mosaic-verdict", help=m("arg.readme_mosaic_verdict"))
    leaf.add_argument("--lot-id", help=m("arg.lot_id"))


def _package_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("final", help=m("arg.readme_final"))
    leaf.add_argument("--cascade", required=True, help=m("arg.readme_cascade"))
    leaf.add_argument("--manifest", dest="manifests", action="append", required=True,
                      help=m("arg.readme_manifest"))  # fmt: skip
    leaf.add_argument("--profile", required=True, help=m("arg.package_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.package_out"))
    leaf.add_argument("--package", action="append", help=m("arg.package_id"))
    leaf.add_argument("--used", action="append", help=m("arg.package_used"))
    leaf.add_argument("--revision", help=m("arg.package_revision"))
    leaf.add_argument("--reserve-gb", type=float, help=m("arg.fit_reserve"))
    leaf.add_argument("--max-mb", type=float, help=m("arg.package_max"))
    leaf.add_argument("--photos", help=m("arg.package_photos"))
    leaf.add_argument("--root", help=m("arg.corpus_root"))
    leaf.add_argument("--folder-name", help=m("arg.package_folder"))
    leaf.add_argument("--title", help=m("arg.package_title"))
    leaf.add_argument("--review", help=m("arg.package_review"))
    leaf.add_argument("--modelpack", dest="modelpacks", action="append",
                      help=m("arg.triage_modelpack"))  # fmt: skip
    leaf.add_argument("--positions", help=m("arg.readme_positions"))
    leaf.add_argument("--info", help=m("arg.readme_info"))
    leaf.add_argument("--lot-id", help=m("arg.lot_id"))
    leaf.add_argument("--mosaic", help=m("arg.readme_mosaic"))


def _backdrop_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("--bounds", nargs=4, type=float, required=True, help=m("arg.backdrop_bounds"))
    leaf.add_argument("--raster", action="append", required=True, help=m("arg.backdrop_raster"))
    leaf.add_argument("--out", required=True, help=m("arg.backdrop_out"))
    leaf.add_argument("--longest-px", type=int, default=4096, help=m("arg.backdrop_longest"))


def lot_arguments(leaf: Any, action: str, m: Any) -> None:
    """lot-results (EPIC-057 Lote 2), lot-retry (Lote 3), lot-manifest (operational lot) and
    lot-readme (EPIC-101)."""
    if action == "lot-preflight":
        _fit_arguments(leaf, m)
        return
    simple = {
        "lot-backdrop": _backdrop_arguments,
        "lot-package": _package_arguments,
        "lot-clean": _clean_arguments,
        "lot-inventory": _inventory_arguments,
    }
    if action in simple:
        simple[action](leaf, m)
        return
    if action == "lot-manifest":
        _manifest_arguments(leaf, m)
        return
    if action == "lot-look-again":
        _again_arguments(leaf, m)
        return
    if action == "lot-references":
        _references_arguments(leaf, m)
        return
    if action == "lot-neighbours":
        leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
        leaf.add_argument("--check", required=True, help=m("arg.neighbour_check"))
        leaf.add_argument("--final", required=True, help=m("arg.neighbour_final"))
        leaf.add_argument("--out", required=True, help=m("arg.lotn_out"))
        leaf.add_argument("--root", help=m("arg.corpus_root"))
        return
    if action == "lot-readme":
        _readme_arguments(leaf, m)
        return
    if action == "lot-retry":
        leaf.add_argument("lot", help=m("arg.lot_lot"))
        leaf.add_argument("--component", action="append", help=m("arg.lot_component"))
        leaf.add_argument("--state", action="append", choices=("partial", "unresolved"),
                          help=m("arg.lot_state"))  # fmt: skip
        leaf.add_argument("--reason", action="append", help=m("arg.lot_reason"))
        leaf.add_argument("--graph", help=m("arg.lot_graph"))
        return
    leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
    leaf.add_argument("--results", required=True, help=m("arg.lot_results"))
    leaf.add_argument("--candidates", required=True, help=m("arg.georef_candidates"))
    leaf.add_argument("--verdicts", required=True, help=m("arg.sgv_verdicts"))
    leaf.add_argument("--out", required=True, help=m("arg.lot_out"))
    leaf.add_argument("--graph", help=m("arg.lot_graph"))
    leaf.add_argument("--components", help=m("arg.lot_components"))
    leaf.add_argument("--project", help=m("arg.lot_project"))
    leaf.add_argument("--lot-id", help=m("arg.lot_id"))
    leaf.add_argument("--previous", help=m("arg.lot_previous"))
