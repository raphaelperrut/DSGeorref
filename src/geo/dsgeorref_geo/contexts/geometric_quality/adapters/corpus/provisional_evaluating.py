"""`dsgeorref ops provisional-components-evaluate DIR --manifest FILE [--root DIR]
[--min-overlap SHARE]` (EPIC-054 Lote 4, ADR-064, D9): a version of the provisional
components against the corpus ground truth.

Each photo's true footprint is its four corners through the homography fitted to its
gcp-set (checked by SHA-256 against the manifest, read from the corpus root, never
copied); its strip is its leakage group. See the domain's evaluation for what is
measured. Prints only ids, counts and overlaps. Exit 0; 3 with a photo without usable
ground truth (left out, listed); 1 unusable inputs.
"""

from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np

from dsgeorref_geo.contexts.reference_discovery.domain import provisional as pc
from dsgeorref_geo.contexts.reference_discovery.domain.provisional.evaluation import evaluate

from ...domain import corpus
from ...domain.corpus.truth import fit_homography, project
from .checking import corpus_root, load
from .evaluating import _gcp
from .filesystem import LocalCorpusFiles
from .provisional_preview import _read

OK, PROBLEMS, UNUSABLE = 0, 3, 1


def _footprints(
    read: pc.ProvisionalComponents, manifest: Any, files: LocalCorpusFiles
) -> tuple[dict[str, tuple[str, Any]], list[str]]:
    truth_of = {
        p.target_asset_id: p.gcp_set_id
        for p in manifest.pairs
        if p.kind == "positive" and p.gcp_set_id is not None
    }
    found, problems = {}, []
    for photo in read.photos:
        if photo.node_id not in truth_of:
            problems.append(f"{photo.node_id}: sem gabarito")
            continue
        try:
            gcp = _gcp(files, manifest, truth_of[photo.node_id])
        except (ValueError, OSError) as error:
            problems.append(f"{photo.node_id}: {error}")
            continue
        h = fit_homography([(x, y, e, n) for _, x, y, e, n in gcp.points])
        corners = np.array([[0, 0], [gcp.width, 0], [gcp.width, gcp.height], [0, gcp.height]])
        quad = [(float(x), float(y)) for x, y in project(h, corners.astype(float))]
        found[photo.node_id] = (gcp.crs, quad)  # plain floats: the report is JSON
    return found, problems


def evaluate_file(
    folder: Path, manifest_path: Path, options: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: root, env, min_overlap (share of the smaller footprint, default 0.2)."""
    try:
        read, _, sha256 = _read(folder)
        manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
        base = corpus_root(manifest, options.get("root"), options.get("env", {}))
        if base is None:
            raise corpus.CorpusError(
                f"raiz do corpus indisponível: use --root ou {manifest.root_env}"
            )
        found, problems = _footprints(read, manifest, LocalCorpusFiles(base))
        share = float(options.get("min_overlap") or 0.2)
        if not 0.0 < share <= 1.0:
            raise corpus.CorpusError("--min-overlap fica entre 0 e 1")
    except (ValueError, KeyError, TypeError, OSError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    crs = Counter(c for c, _ in found.values()).most_common(1)
    footprints = {n: quad for n, (c, quad) in found.items() if crs and c == crs[0][0]}
    problems += [f"{n}: gabarito em outro CRS" for n in found if n not in footprints]
    strips = {a.asset_id: a.leakage_group for a in manifest.assets}
    report: dict[str, Any] = {"components_id": read.components_id, "components_sha256": sha256}
    report |= evaluate(read, footprints, strips, share)
    report |= {"ok": not problems, "problems": problems}
    return report, OK if not problems else PROBLEMS
