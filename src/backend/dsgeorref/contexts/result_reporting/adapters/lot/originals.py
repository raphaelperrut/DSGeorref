"""The photographs a lot began with, and how each one went (EPIC-113 Lote 6, ADR-084): read from
the folder they came from, the manifests, the search of the place and the verdicts of the SGV.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dsgeorref.contexts.result_reporting.adapters.lot import inputs
from dsgeorref.contexts.result_reporting.domain.lot.photos import Original

IMAGE = (".tif", ".tiff")
VERDICTS = "*/vereditos*/*.json"


def _files(folder: Any) -> dict[str, Path]:
    """By name, the photographs of the folder; none when it is not there any more."""
    if not folder or not Path(folder).is_dir():
        return {}
    return {p.stem: p for p in sorted(Path(folder).iterdir()) if p.suffix.lower() in IMAGE}


def _placed(path: Any) -> tuple[dict[str, dict[str, Any]], list[str]]:
    if path is None or not Path(path).is_file():
        return {}, []
    found = inputs.read(Path(path))
    keys = ("longitude", "latitude", "turn_deg")
    places = {p["name"]: {k: p.get(k) for k in keys} for p in found.get("photos", ())}
    return places, [str(name) for name in found.get("without_position", ())]


def _targets(manifests: Sequence[Path]) -> tuple[dict[str, Mapping[str, Any]], dict[str, str]]:
    """The photographs of the manifests by name, and whose each pair is."""
    assets: dict[str, Mapping[str, Any]] = {}
    whose: dict[str, str] = {}
    for path in manifests:
        document = inputs.read(path)
        targets = {a["asset_id"]: a for a in document["assets"] if a["role"] == "target"}
        names = {key: Path(str(a["path"]).replace("\\", "/")).stem for key, a in targets.items()}
        assets |= {names[key]: a for key, a in targets.items()}
        for pair in document["pairs"]:
            if pair.get("target_asset_id") in names:
                whose[pair["pair_id"]] = names[pair["target_asset_id"]]
    return assets, whose


def _tries(
    cascade: Path, whose: Mapping[str, str], delivered: set[str], references: Mapping[str, Any]
) -> dict[str, list[dict[str, Any]]]:
    """Every comparison of the photos without a file, in the order they were made."""
    found: dict[str, list[dict[str, Any]]] = {}
    for file in sorted(cascade.glob(VERDICTS), key=lambda p: (p.stat().st_mtime_ns, str(p))):
        name = whose.get(file.stem)
        if name is None or name in delivered:
            continue
        verdict, reference = inputs.read(file), references.get(file.stem, {})
        gates = {g["name"]: g["value"] for g in verdict["hard_gates"]}
        error = verdict["metrics"].get("transfer_error_p50_m") or {}
        found.setdefault(name, []).append({
            "attempt": file.parent.parent.name,
            "reference": reference.get("name"),
            "acquired": reference.get("acquired"),
            "gsd_m": reference.get("gsd_m"),
            "verdict": verdict["verdict"],
            "inliers": gates.get("min_inliers"),
            "p50_m": error.get("value"),
        })  # fmt: skip
    return found


def originals(cascade: Path, delivered: set[str], options: Mapping[str, Any]) -> list[Original]:
    """`options`: manifests, positions, photos (the folder they came from), root."""
    manifests = [Path(m) for m in options["manifests"]]
    files, (places, unplaced) = _files(options.get("photos")), _placed(options.get("positions"))
    assets, whose = _targets(manifests)
    tries = _tries(cascade, whose, delivered, inputs.references(manifests))
    names = {*files, *assets, *places, *unplaced}
    if files:  # the lot is what is in its folder
        names = {*files, *delivered}
    root, found = options.get("root"), []
    for name in sorted(names):
        asset = assets.get(name, {})
        inside = str(asset["path"]).replace("\\", "/") if asset else None
        path = files.get(name) or (Path(root) / inside if root and inside else None)
        file = path.name if path else Path(inside).name if inside else None
        found.append(Original(name, file, None if path is None else str(path),
                              asset.get("sha256"), places.get(name),
                              tuple(tries.get(name, ()))))  # fmt: skip
    return found
