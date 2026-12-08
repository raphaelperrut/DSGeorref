"""`dsgeorref ops georef-render-demo MANIFEST --output-profile FILE --out DIR [--root DIR]
[--capture FILE] [--pair ID ...]` (EPIC-044 Lote 3): a development demonstration, never an
operational output.

No AST-10 photo is accepted by the SGV yet, so none becomes a COG through georef-render.
To see the outputs on real photos, this command renders each positive pair's photo with
the homography fitted to the Owner's ground-truth points (its gcp-set, the floor of every
candidate), through the very same renderer, validator and publication as georef-render:
- every output says it is not operational: `render.json` (`operational: false`), the COG
  tag `DSGEOREF_OPERATIONAL` and `demo.json`; no provenance is written, and nothing here
  may enter a result, a plan or a delivery;
- the photo and the gcp-set are checked against the manifest's SHA-256;
- `OUT/demo.json` keeps only what may enter the repository: per photo, the floor RMSE of
  the ground truth, the grids, the resolution and the SHA-256 of every output; never a
  point, never an image.
A photo that cannot be rendered is told apart and the rest goes on. Exit 0 every photo
rendered; 3 some photo apart; 1 unusable input.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.adapters.output.producing import Source, render_source
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg
from dsgeorref_geo.contexts.georeferencing.domain import output as out

from ...domain import corpus
from ...domain.corpus.gcp import gcp_violations, parse_gcp_set
from ...domain.corpus.records import Manifest
from ...domain.corpus.truth import fit_homography, floor_rmse
from .checking import corpus_root, load
from .filesystem import LocalCorpusFiles, OutsideRoot

OK, PROBLEMS, UNUSABLE = 0, 3, 1
DEMO_SCHEMA_VERSION = "1.0.0"


@dataclass(frozen=True)
class GroundTruth:
    """A photo with the homography fitted to its ground-truth points (out.Renderable)."""

    candidate_id: str
    homography: hg.Homography | None
    target_size: tuple[int, int]
    target_sha256: str


def _truth(
    manifest: Manifest, files: LocalCorpusFiles, pair_id: str
) -> tuple[GroundTruth, str, float]:
    pair = next(p for p in manifest.pairs if p.pair_id == pair_id)
    entry = next((g for g in manifest.gcp_sets if g.gcp_set_id == pair.gcp_set_id), None)
    if entry is None:
        raise corpus.CorpusError("par sem gabarito")
    if files.size(entry.path) is None or files.sha256(entry.path) != entry.sha256:
        raise corpus.CorpusError("gabarito ausente ou com SHA-256 diferente do manifesto")
    gcp = parse_gcp_set(files.read_json(entry.path))
    if violations := gcp_violations(gcp):
        raise corpus.CorpusError(violations[0])
    points = [(x, y, e, n) for _, x, y, e, n in gcp.points]
    matrix = fit_homography(points)
    frame = hg.MapFrame(gcp.crs)
    truth = GroundTruth(
        candidate_id=f"gabarito:{gcp.gcp_set_id}",
        homography=hg.Homography.of(matrix.tolist(), frame),
        target_size=(gcp.width, gcp.height),
        target_sha256=gcp.target_sha256,
    )
    return truth, entry.sha256, floor_rmse(points)


def _metrics(report: Mapping[str, Any], grid: Mapping[str, Any], floor: float) -> dict[str, Any]:
    return {
        "floor_rmse_m": floor,
        "photo_sha256": report["photo_sha256"],
        "gcp_set_sha256": report["candidate_sha256"],
        "resolution": grid["resolution"],
        "grids": {
            k: {f: grid[k][f] for f in ("crs", "width", "height", "pixel_size")}
            for k in ("technical", "delivery")
        },
        "outputs": [
            {
                "grid": o["grid"],
                "sha256": o["file"]["sha256"],
                "validity_sha256": o["validity"]["sha256"],
                "valid_pixels": o["valid_pixels"],
            }
            for o in report["outputs"]
        ],
    }


def _pairs(manifest: Manifest, wanted: Iterable[str]) -> list[str]:
    positives = [p.pair_id for p in manifest.pairs if p.kind == "positive" and p.gcp_set_id]
    chosen = list(wanted)
    if unknown := sorted(set(chosen) - set(positives)):
        raise corpus.CorpusError(f"par positivo com gabarito não encontrado: {', '.join(unknown)}")
    return [p for p in positives if p in chosen] if chosen else positives


def demo_file(
    manifest_path: Path, profile_path: Path, target: Path, options: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: root, env, capture (path or None), pairs (ids, empty for all)."""
    try:
        manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
        profile = out.parse_output_profile(load(profile_path, "perfil de saída"))
        capture_path = options.get("capture")
        capture = None if capture_path is None else out.parse_capture(load(capture_path, "captura"))
        base = corpus_root(manifest, options.get("root"), options.get("env", {}))
        if base is None:
            raise corpus.CorpusError(
                f"raiz do corpus indisponível: use --root ou {manifest.root_env}"
            )
        pairs = _pairs(manifest, options.get("pairs") or ())
        target.mkdir(parents=True, exist_ok=True)
    except (hg.GeoreferencingError, corpus.CorpusError, OSError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    files, assets = LocalCorpusFiles(base), {a.asset_id: a for a in manifest.assets}
    photos, apart = {}, []
    for pair_id in pairs:
        try:
            truth, gcp_sha, floor = _truth(manifest, files, pair_id)
            pair = next(p for p in manifest.pairs if p.pair_id == pair_id)
            photo = files.locate(assets[pair.target_asset_id].path)
            source = Source(
                truth, gcp_sha, operational=False, project=f"corpus:{manifest.corpus_id}"
            )
            report = render_source(photo, source, profile, capture, target / pair_id)
            grid = json.loads((target / pair_id / "output-grid.json").read_text("utf-8"))
            photos[pair_id] = _metrics(report, grid, floor)
        except OutsideRoot as error:
            return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE
        except (ValueError, OSError, KeyError, StopIteration) as error:
            apart.append(f"{pair_id}: {error}")
    document = {
        "schema_version": DEMO_SCHEMA_VERSION,
        "operational": False,
        "purpose": "demonstração de desenvolvimento do EPIC-044: homografia do gabarito",
        "corpus_digest": manifest.digest,
        "profile": profile.reference(),
        "photos": photos,
        "problems": apart,
    }
    text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
    (target / "demo.json").write_text(text, encoding="utf-8")
    digest = hashlib.sha256(text.encode()).hexdigest()
    return {
        "ok": not apart,
        "rendered": sorted(photos),
        "demo_sha256": digest,
        "problems": apart,
    }, (OK if not apart else PROBLEMS)
