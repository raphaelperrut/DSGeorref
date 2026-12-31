"""Where each GeoTIFF of a finished lot came from (EPIC-049, ADR-090), read from the provenance
its output folder has: the photograph, the scene, the terrain, the AI and the profiles, each by
its SHA-256. A lot made before the matching went to the output folder is looked for in its
cascades; what was never written is said to be missing, and nothing is made up.
"""

from collections.abc import Iterator, Mapping
from functools import cached_property
from pathlib import Path
from typing import Any

from dsgeorref.contexts.artifact_provenance.adapters.provenance.tracing import (
    MATCHING,
    RENDER,
    Matchings,
    read,
)
from dsgeorref.contexts.job_orchestration.application.lots.ports import Record

REPORTS, PACKAGE = "relatorios", "pacote.json"
MEMBERS = ("candidate", "verdict")  # made by the lot itself, on the way
PROGRAM, LICENCE = "dsgeorref", "dem_license"


def _link(step: str, role: str, given: Mapping[str, Any], **more: Any) -> Record:
    told = {"version": None, "origin": None, "license": None} | more
    return {"step": step, "role": role, "name": given["name"], "sha256": given["sha256"], **told}


def _links(step: str, document: Mapping[str, Any], known: Mapping[str, Any]) -> Iterator[Record]:
    """`known`: by SHA-256, the origin and the licence the lot's package tells."""
    policies = {p["kind"]: p for p in document["policies"]}
    terrain = policies.pop(LICENCE, {}).get("id")
    for found in document["inputs"]:
        if found["role"] in MEMBERS:
            continue
        told = known.get(found["sha256"], {})
        licence = terrain if found["role"] == "dem_tile" else told.get("license")
        yield _link(step, found["role"], found, origin=told.get("origin"), license=licence)
    for kind, policy in policies.items():
        yield _link(step, kind, {**policy, "name": policy["id"]}, version=policy["version"])
    if model := document["activity"]["runner"]["model"]:
        yield _link(step, "model", model, version=model["version"], license=model["license"])


def _device(runner: Mapping[str, Any]) -> str | None:
    """Until this was put right every record said `cpu`; those do not name the AI's library, and
    who does not know does not say."""
    if runner["kind"] == "model":
        runtime = runner["libraries"].get("onnxruntime")
        if runtime is None or runtime.endswith("+cuda"):
            return runtime and "cuda"
    return str(runner["device"]["kind"])


def _matching(document: Mapping[str, Any]) -> Record:
    activity = document["activity"]
    runner = activity["runner"]
    return {
        "by": runner["runner_id"],
        "version": runner["runner_version"],
        "device": _device(runner),
        "at": activity["ended_at"],
    }


class Origins:
    def __init__(self, output: Path, where: Path) -> None:
        self.output, self.reports = output, where / REPORTS
        left_out = (read(where / PACKAGE) or {}).get("left_out", [])
        self.known = {row["sha256"]: row for row in left_out if row.get("sha256")}

    @cached_property
    def _older(self) -> Matchings:
        return Matchings(self.output.glob("cascata*"))

    def of(self, name: str) -> Record | None:
        """None when the photo has no GeoTIFF, or its record does not say what it should."""
        render = read(self.reports / f"{name}{RENDER}")
        if render is None:
            return None
        matching = read(self.reports / f"{name}{MATCHING}")
        try:
            if matching is None and (older := self._older.of(render)):
                matching = read(older)
            activity = render["activity"]
            links = [*_links("render", render, self.known)]
            if matching is not None:
                links = [*_links("georeference", matching, self.known), *links]
            return {
                "links": links,
                "matching": None if matching is None else _matching(matching),
                "at": activity["ended_at"],
                "program": activity["runner"]["libraries"].get(PROGRAM),
            }
        except (KeyError, TypeError, AttributeError):
            return None
