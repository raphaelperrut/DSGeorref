"""A relative-mosaic document read back (EPIC-101): the evidence it keeps (the overlaps and
their homographies) is enough to verify it, or to align parts of it again, without matching
the photos again."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ..domain.graph import Edge
from ..domain.profile import MosaicError
from .building import Frame, sha256_of

NAME = "mosaico-relativo.json"
READ = ("1.1.0", "1.2.0")
EVIDENCE = "1.2.0"


@dataclass(frozen=True)
class Stored:
    document: dict[str, Any]
    file: Path
    frames: dict[str, Frame]
    edges: list[Edge]  # every overlap with evidence, in work pixels
    scale: int

    def of(self, mosaic: Mapping[str, Any]) -> list[Edge]:
        """The overlaps the mosaic rests on: its photos' ones, without the given up."""
        out = {(e["a"], e["b"]) for e in mosaic["dropped_overlaps"]}
        out |= {(e["a"], e["b"]) for e in self.document["weak_bridges_dropped"]}
        inside = set(mosaic["photos"])
        return [e for e in self.edges if e.a in inside and e.b in inside and (e.a, e.b) not in out]


def read_document(path: Path) -> tuple[dict[str, Any], Path]:
    file = path / NAME if path.is_dir() else path
    document = json.loads(file.read_text(encoding="utf-8"))
    if document.get("schema_version") not in READ:
        raise MosaicError(f"mosaico relativo: schema_version deve ser {' ou '.join(READ)}")
    return document, file


def read_stored(path: Path) -> Stored:
    document, file = read_document(path)
    if document["schema_version"] != EVIDENCE:
        raise MosaicError(
            f"o mosaico é {document['schema_version']}, sem as homografias das sobreposições: "
            "rode relative-mosaic de novo"
        )
    scale = int(document["work_scale"])
    down = np.diag([1 / scale, 1 / scale, 1.0])
    edges = []
    for row in document["pairs"]:
        matrix = down @ np.asarray(row["homography"], np.float64) @ np.linalg.inv(down)
        edges.append(Edge(row["a"], row["b"], int(row["inliers"]), matrix / matrix[2, 2]))
    frames = {
        p["name"]: Frame(p["name"], Path(p["path"]), (int(p["width"]), int(p["height"])))
        for p in document["photos"]
    }
    return Stored(document, file, frames, edges, scale)


def unchanged(document: Mapping[str, Any]) -> None:
    """MosaicError when a photo is not the one the mosaic was made of."""
    for photo in document["photos"]:
        path = Path(photo["path"])
        if not path.is_file() or sha256_of(path) != photo["sha256"]:
            raise MosaicError(f"a foto {photo['name']} mudou ou sumiu desde o mosaico: {path}")
