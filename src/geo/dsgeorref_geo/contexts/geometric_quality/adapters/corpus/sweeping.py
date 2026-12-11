"""`dsgeorref ops georef-estimation-sweep MANIFEST --profile FILE --out DIR [--grid
METHOD:T1,T2,...] [--root DIR] [--pair ID ...] [--search DIR] [--masks DIR]` (EPIC-051
Lote 3, ADR-045; decisions D4 and D5 of the Owner, 11/12/2026).

The same corpus, one matching per pair, many estimations. Each point of the grid (an
estimator and its threshold, in working pixels) is a variant of the base profile that
changes only `estimation.method` and `estimation.threshold_px`. Each variant is written to
OUT/perfis/<name>.json and run with `georef-run`'s own code into OUT/<name>/, an ordinary
run folder that georef-evaluate and georef-verify read as any other. The MatchSet of each
pair is found once (sharing.py) and every variant only estimates.

Variants are always provisional: they are experiments, not profiles to use. The one D5
chooses becomes a new calibrated profile, run again from scratch with `georef-run`.

The default grid is D4's: USAC_MAGSAC and RANSAC at 2, 3, 5, 8 and 12 px. With an AI
matcher (BC-009 builds the external run, `ops georef-estimation-sweep ... --modelpack`),
the correspondences come from it, as in `georef-escalate`.

Writes OUT/sweep.json (estimation-sweep 1.0.0): the base profile, the grid and, per
variant, its folder, its profile's SHA-256 and the run summary. Exit 0 every variant ran
every pair; 3 some pair could not run; 1 unusable input.
"""

import copy
import json
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.adapters.sharing import shared_matches
from dsgeorref_geo.contexts.georeferencing.domain import homography

from ...domain import corpus
from .checking import load
from .running import OK, PROBLEMS, UNUSABLE, ExternalRun, run_file

SCHEMA_VERSION = "1.0.0"
THRESHOLDS = (2.0, 3.0, 5.0, 8.0, 12.0)
GRID = tuple((m, t) for m in ("USAC_MAGSAC", "RANSAC") for t in THRESHOLDS)  # D4
MAX_VARIANTS = 40


def parse_grid(values: Iterable[str]) -> tuple[tuple[str, float], ...]:
    """`METHOD:T1,T2,...` per value; empty: D4's grid."""
    grid: list[tuple[str, float]] = []
    for value in values:
        method, _, thresholds = value.partition(":")
        if method not in ("USAC_MAGSAC", "RANSAC") or not thresholds:
            raise ValueError(f"grade inválida: {value} (use USAC_MAGSAC:2,3,5 ou RANSAC:...)")
        for raw in thresholds.split(","):
            threshold = float(raw)
            if not 0 < threshold <= 1e4:
                raise ValueError(f"limiar fora da faixa: {raw}")
            grid.append((method, threshold))
    found = tuple(grid) or GRID
    if len(set(found)) != len(found) or len(found) > MAX_VARIANTS:
        raise ValueError(f"grade com variantes repetidas ou mais de {MAX_VARIANTS}")
    return found


def variant_name(method: str, threshold: float) -> str:
    return f"{method.lower()}-{threshold:g}px"


def variant_document(base: Mapping[str, Any], method: str, threshold: float) -> dict[str, Any]:
    document = copy.deepcopy(dict(base))
    document["estimation"]["method"] = method
    document["estimation"]["threshold_px"] = threshold
    document["provisional"] = True
    return document


def _variants(base_path: Path, grid: tuple[tuple[str, float], ...], out: Path) -> list[Any]:
    base = load(base_path, "perfil")
    homography.parse_profile(base)  # the base must be a valid profile
    folder = out / "perfis"
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for method, threshold in grid:
        document = variant_document(base, method, threshold)
        profile = homography.parse_profile(document)
        path = folder / f"{variant_name(method, threshold)}.json"
        path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
        rows.append((method, threshold, path, profile.sha256))
    return rows


def sweep_file(
    manifest_path: Path,
    profile_path: Path,
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
    options: Mapping[str, Any],
    external: ExternalRun | None = None,
) -> tuple[dict[str, Any], int]:
    """`options`: grid (METHOD:T,... strings), pairs, search, masks."""
    try:
        grid = parse_grid(options.get("grid") or ())
        if out.exists() and any(out.iterdir()):
            raise ValueError(f"a pasta de saída já tem conteúdo: {out}")
        variants = _variants(profile_path, grid, out)
    except (ValueError, OSError, homography.GeoreferencingError, corpus.CorpusError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    started, rows, worst = time.monotonic(), [], OK
    with shared_matches():
        for method, threshold, path, sha in variants:
            name = variant_name(method, threshold)
            summary, code = run_file(
                manifest_path,
                path,
                out / name,
                root,
                env,
                options.get("pairs") or (),
                options.get("search"),
                options.get("masks"),
                external,
            )
            if code == UNUSABLE:
                return summary, UNUSABLE
            worst = PROBLEMS if code == PROBLEMS else worst
            rows.append(
                {
                    "variant": name,
                    "method": method,
                    "threshold_px": threshold,
                    "folder": name,
                    "profile_sha256": sha,
                    "estimated": summary["estimated"],
                    "failed": summary["failed"],
                    "problems": summary["problems"],
                }
            )
    report = {
        "schema_version": SCHEMA_VERSION,
        "ok": worst == OK,
        "base_profile": {"path": str(profile_path), "sha256": load_sha(profile_path)},
        "matcher": None if external is None else homography.matcher_use_document(external.use),
        "grid": [{"method": m, "threshold_px": t} for m, t in grid],
        "variants": rows,
        "seconds": round(time.monotonic() - started, 1),
    }
    (out / "sweep.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report, worst


def load_sha(path: Path) -> str:
    return homography.profile_digest(load(path, "perfil"))
