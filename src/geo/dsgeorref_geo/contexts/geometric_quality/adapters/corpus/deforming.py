"""`dsgeorref ops lot-heat LOT --reports DIR [--out DIR] [--profile FILE]` (EPIC-038 Lote 1,
ADR-094, REQ-QUAL-003): the heat map of each delivered photo of a lot, in
`<photo>_georref.deformation.json` (`deformation-profile` 1.0.0) beside its other reports.

LOT is the folder of the lot, with its cascades; DIR, where the reports of the GeoTIFFs are
(`cascata\\entrega\\final`). Each photo is measured on what made its GeoTIFF, found by the
SHA-256 its provenance gives: the matching, and, for an orthophoto, the same camera over the same
terrain. No image is read, nothing is georeferenced again and no other file changes. One already
measured with this profile, from the same GeoTIFF, is kept. A photo that cannot be measured is
told apart (`problems`) and has no map.
Exit 0 every photo; 3 some without a map; 1 unusable input.
"""

import json
import math
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np

from dsgeorref_geo.contexts.georeferencing.adapters.camera.choosing import ProductChooser
from dsgeorref_geo.contexts.georeferencing.adapters.output.crs import transforms
from dsgeorref_geo.contexts.georeferencing.adapters.output.ortho import MARGIN_M
from dsgeorref_geo.contexts.georeferencing.domain import homography
from dsgeorref_geo.contexts.georeferencing.domain import output as out

from ...domain import corpus
from ...domain import deformation as heat
from ...domain.deformation.field import Field, Move
from .checking import load
from .reproduction_package import MATCHING, RENDER, Found, Missing, _project, sha_of

OK, PROBLEMS, UNUSABLE = 0, 3, 1
REPORT, DELIVERY = "_georref.deformation.json", "EPSG:4674"
PROFILE = Path(__file__).resolve().parents[7] / "infra/result-profiles/mapa-de-calor-0.1.0.json"


class Measuring:
    """The photos of a lot; the terrain is opened once for each project."""

    def __init__(self, lot: Path, reports: Path, profile: heat.HeatProfile) -> None:
        self.found, self.reports, self.profile = Found(lot), reports, profile
        self.choosers: dict[Path, ProductChooser] = {}

    def _report(self, name: str, what: str) -> dict[str, Any]:
        return dict(load(self.reports / f"{name}_georref.{what}.json", what))

    def _chooser(self, candidate: Path) -> ProductChooser:
        project = _project(self.found, candidate)
        if project not in self.choosers:
            self.choosers[project] = ProductChooser(project)
        return self.choosers[project]

    def _locate(self, candidate: Path, pose_sha: str | None, crs: str, area: Any) -> Move:
        """The camera over the terrain, both the ones that made the orthophoto."""
        chooser = self._chooser(candidate)
        kept = chooser.pose(candidate.parent, candidate.stem)
        if kept is None or kept[1] is None or kept[2] != pose_sha:
            raise Missing("a câmera desta ortofoto não está mais na pasta do lote")
        pose, window = kept[1], chooser.reader.window(area, crs)

        def locate(east: Any, north: Any) -> tuple[Any, Any]:
            shape, x, y = np.shape(east), np.ravel(east), np.ravel(north)
            column, row = pose.project(x, y, np.asarray(window.sample(x, y), float))
            return np.reshape(column, shape), np.reshape(row, shape)

        return locate

    def _placing(
        self, candidate: Path, known: homography.HomographyCandidate, render: Mapping[str, Any],
        extent: tuple[float, float, float, float],
    ) -> heat.Placing:  # fmt: skip
        matrix = known.homography
        if matrix is None:
            raise Missing("o casamento desta foto não tem homografia")
        crs, product = matrix.frame.crs, render["product"]
        to_ground = transforms(crs, DELIVERY).to_technical
        if product["product"] == "orthophoto":
            x, y = (np.array([extent[i] for i in side]) for side in ((0, 0, 2, 2), (1, 3, 1, 3)))
            east, north = to_ground(x, y)
            area = (float(east.min()) - MARGIN_M, float(north.min()) - MARGIN_M,
                    float(east.max()) + MARGIN_M, float(north.max()) + MARGIN_M)  # fmt: skip
            locate = self._locate(candidate, product["camera_pose"], crs, area)
        else:

            def locate(east: Any, north: Any) -> tuple[Any, Any]:
                return out.to_photo(matrix, np.asarray(east), np.asarray(north))

        return heat.Placing(known.target_size, extent, to_ground, locate)

    def document(self, name: str) -> dict[str, Any]:
        record, render = self._report(name, "provenance"), self._report(name, "render")
        inputs = {i["role"]: i for i in record["inputs"]}
        candidate = self.found.member(inputs["candidate"], "o casamento")
        known = homography.parse_candidate(load(candidate, "casamento"))
        grid = self._report(name, "output-grid")["delivery"]
        x0, dx, _, y0, _, dy = grid["geotransform"]
        extent = (x0, y0 + dy * grid["height"], x0 + dx * grid["width"], y0)
        placing = self._placing(candidate, known, render, extent)
        points = _points(known)
        field = heat.measure(placing, points, self.profile)
        gates = self._report(name, "sgv-verdict")["review_gates"]
        return {
            "schema_version": heat.VERSION,
            "photo": name,
            "profile": {"profile_id": self.profile.profile_id, "sha256": self.profile.sha256},
            "render_sha256": sha_of(self.reports / f"{name}_georref.render.json"),
            "candidate_sha256": inputs["candidate"]["sha256"],
            "breaks": {
                "precision_m": list(self.profile.precision_breaks_m),
                "stretch_pct": list(self.profile.stretch_breaks_pct),
            },
            "measured_on": render["product"]["product"],
            "summary": heat.summary(field),
            "flags": heat.flags(field, gates),
            "grid": _grid(field, extent, self.profile.cells_per_side),
            "outline": _edge(heat.outline(placing, field)),
            "points": _told(placing, known, points, field),
        }


def _points(known: homography.HomographyCandidate) -> heat.Points:
    """The ones the matching kept, which are the ones the verifier measures."""
    rows = np.array(known.inliers or (), float).reshape(-1, 4)
    return heat.Points(rows[:, :2], rows[:, 2:])


def _row(values: Any, digits: int) -> list[float | None]:
    return [round(float(v), digits) if math.isfinite(v) else None for v in np.ravel(values)]


def _grid(field: Field, extent: tuple[float, ...], side: int) -> dict[str, Any]:
    return {
        "crs": DELIVERY,
        "extent": [round(v, 9) for v in extent],
        "columns": side,
        "rows": side,
        "inside": "".join("1" if v else "0" for v in np.ravel(field.inside)),
        "precision_m": _row(field.precision_m, 1),
        "stretch_pct": _row(field.stretch_pct, 2),
    }


def _edge(ring: list[list[float]] | None) -> list[list[float]] | None:
    return None if ring is None else [[round(x, 6), round(y, 6)] for x, y in ring]


def _told(
    placing: heat.Placing, known: homography.HomographyCandidate, points: heat.Points, field: Field
) -> list[list[float]]:
    """(longitude, latitude, error in metres) of each point."""
    if not len(points.ground) or known.homography is None:
        return []
    move = transforms(known.homography.frame.crs, DELIVERY).to_delivery
    x, y = move(points.ground[:, 0], points.ground[:, 1])
    return [[round(float(a), 6), round(float(b), 6), round(float(e), 1)]
            for a, b, e in zip(x, y, field.errors_m, strict=True) if math.isfinite(e)]  # fmt: skip


def _names(reports: Path) -> list[str]:
    records = (p.name for p in sorted(reports.glob(f"*{RENDER}")))
    return [n.removesuffix(RENDER) for n in records if not n.endswith(MATCHING)]


def _measured(path: Path, reports: Path, name: str) -> dict[str, Any] | None:
    """What is there, if it is of the GeoTIFF that is there."""
    try:
        document = dict(json.loads(path.read_text(encoding="utf-8")))
        same = document["render_sha256"] == sha_of(reports / f"{name}_georref.render.json")
        return document if same and document["schema_version"] == heat.VERSION else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write(path: Path, document: dict[str, Any]) -> None:
    waiting = path.with_name(f".{path.name}")
    text = json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n"
    waiting.write_text(text, encoding="utf-8")
    os.replace(waiting, path)


def _one(measuring: Measuring, target: Path, name: str, there: bool) -> tuple[bool, str | None]:
    """Measures a photo: whether it is out of the limits, or why it has no map. One that cannot
    be measured never stops the others; what was `there`, of the same GeoTIFF, stays."""
    path = target / f"{name}{REPORT}"
    try:
        document = measuring.document(name)
        _write(path, document)
    except (ValueError, OSError, KeyError, TypeError, StopIteration) as error:
        if not there:
            path.unlink(missing_ok=True)  # one of another GeoTIFF would lie
        why = str(error) if isinstance(error, ValueError | OSError) else repr(error)
        return False, f"{name}: {why}"
    return bool(document["flags"]), None


def heat_file(
    lot: Path, reports: Path, target: Path | None = None, profile_path: Path | None = None
) -> tuple[dict[str, Any], int]:
    try:
        target = target or reports
        profile = heat.parse_heat_profile(load(profile_path or PROFILE, "perfil do mapa de calor"))
        names = _names(reports)
        if not names:
            raise corpus.CorpusError(f"nenhuma foto georreferenciada em {reports}")
        target.mkdir(parents=True, exist_ok=True)
    except (ValueError, OSError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    there = {n: _measured(target / f"{n}{REPORT}", reports, n) for n in names}
    kept = [n for n, d in there.items() if d and d["profile"]["sha256"] == profile.sha256]
    found: dict[str, tuple[bool, str | None]] = {}
    if todo := [n for n in names if n not in kept]:
        measuring = Measuring(lot, reports, profile)  # it looks at every cascade
        found = {n: _one(measuring, target, n, there[n] is not None) for n in todo}
    problems = [why for _, why in found.values() if why]
    report = {"ok": not problems, "photos": len(names), "made": len(found) - len(problems),
              "kept": len(kept), "flagged": sorted(filter(lambda n: found[n][0], found)),
              "problems": problems}  # fmt: skip
    return report, OK if not problems else PROBLEMS
