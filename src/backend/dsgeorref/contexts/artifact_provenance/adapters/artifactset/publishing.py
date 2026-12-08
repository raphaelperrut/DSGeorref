"""Publish an ArtifactSet atomically (EPIC-046 Lote 2, REQ-ART-003, REQ-RAS-005, SPEC-005).

In order, under the staging lock (staging.py), each step a point where a fault may be
injected (`fault(step)`), to prove that no failure leaves a set half published:
1. `copy`: every file of the request is copied into staging, fsynced, measured, hashed;
2. `fsync`: every directory of the staging is fsynced;
3. `describe`: the descriptors are made; a geospatial kind with no declared metadata gets
   what the independent reader finds; ids are given, lineage names resolved;
4. `validate`: every HARD validator of every profile passes on the staged bytes (the COG
   layout by the parser of the bytes, the declared metadata against the file read back:
   the round-trip of REQ-RAS-005), then the SGV gate (gate.py);
5. `manifest`: the manifest 2.0.0 is sealed, read back against the contract and written;
6. `verify`: the whole staging passes the independent verifier, as a reader will see it;
7. `record`: the publication record (PUBLISHED, with its fsync evidence) is written;
8. `rename`: one atomic rename makes the set public in `ROOT/<artifact_set_id>/`, and the
   root is fsynced;
9. `readonly`: files 0444, folders 0555.
An error before the rename sends the staging, whole, to `.failed` with a FAILED record;
a crash leaves it in `.staging`, unlocked, for `ops artifactset-recover`.
"""

import json
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ...domain import artifactset as ast
from . import staging as st
from .checks import run_profile
from .ports import SGV_SCHEMA, Ports
from .verifying import resolve, verify_bundle

Fault = Callable[[str], None]


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_id() -> str:
    return str(uuid.uuid4())


class Context:
    """What one publication carries from step to step."""

    def __init__(
        self,
        root: Path,
        kinds: Mapping[str, ast.Kind],
        profiles: Mapping[str, ast.Profile],
        ports: Ports,
    ) -> None:
        self.root, self.kinds, self.profiles, self.ports = root, kinds, profiles, ports
        self.ids: dict[str, str] = {}
        self.descriptors: list[dict[str, Any]] = []
        self.soft: list[str] = []
        self.fsynced = 0


def _descriptor(
    ctx: Context, item: ast.Item, folder: Path, measured: tuple[int, str], when: str
) -> dict[str, Any]:
    kind = ctx.kinds[item.kind]
    geo = item.geospatial
    if geo is None and kind.geospatial_required:
        if ctx.ports.describe is None:
            raise ast.ArtifactSetError(
                "VALIDATION_HARD_FAIL", "sem leitor de raster nesta instância"
            )
        geo = dict(ctx.ports.describe(folder / item.relative_path))
    lineage = []
    for name in item.lineage_inputs:
        lineage.append(ctx.ids.get(name, name))
    return {
        "artifact_id": ctx.ids[item.logical_name], "artifact_kind": item.kind,
        "logical_name": item.logical_name, "relative_path": item.relative_path,
        "media_type": item.media_type, "size_bytes": measured[0], "sha256": measured[1],
        "role": item.role, "validation_profile_id": kind.default_profile, "created_at": when,
        "geospatial": geo, "lineage_inputs": lineage, "properties": dict(item.properties),
    }  # fmt: skip


def _validate(ctx: Context, folder: Path, inputs: list[dict[str, str]]) -> None:
    hard: list[str] = []
    for d in ctx.descriptors:
        profile = ctx.profiles.get(d["validation_profile_id"])
        if profile is None:
            raise ast.ArtifactSetError(
                "ARTIFACT_KIND_UNKNOWN", f"sem perfil {d['validation_profile_id']}"
            )
        found, soft = run_profile(folder / d["relative_path"], d, profile, ctx.ports)
        hard += found
        ctx.soft += soft
    if hard:
        raise ast.ArtifactSetError("VALIDATION_HARD_FAIL", "; ".join(hard))
    reader = ctx.ports.parsers.get(SGV_SCHEMA)
    verdicts = {}
    for d in (d for d in ctx.descriptors if d["artifact_kind"] == "SGV_REPORT"):
        if reader is None:
            raise ast.ArtifactSetError("VALIDATION_HARD_FAIL", "sem leitor de relatório do SGV")
        verdicts[d["artifact_id"]] = reader(
            json.loads((folder / d["relative_path"]).read_text(encoding="utf-8"))
        )
    ast.sgv_gate(ctx.descriptors, inputs, verdicts)


def _manifest(
    ctx: Context, request: ast.Request, set_id: str, ids: tuple[str, str], when: str
) -> dict[str, Any]:
    staging_id, record_id = ids
    document = ast.sealed({
        "schema_version": ast.SCHEMA_VERSION, "artifact_set_id": set_id,
        "artifact_set_version": request.version, "project_id": request.project_id,
        "attempt_id": None, "producer": dict(request.producer), "created_at": when,
        "inputs": [dict(i) for i in request.inputs], "artifacts": ctx.descriptors,
        "lineage": dict(request.lineage),
        "publication": {"status": "PUBLISHED", "staging_id": staging_id, "published_at": when,
                        "publication_record_id": record_id},
        "root_digest": ast.ZERO,
    })  # fmt: skip
    ast.parse_manifest(document, ctx.kinds, set(ctx.profiles))
    return document


def _stage(
    ctx: Context,
    request: ast.Request,
    source: Path,
    folder: Path,
    fault: Fault,
    clock: Callable[[], str],
) -> None:
    fault("copy")
    measured = {}
    for item in request.items:
        ctx.ids[item.logical_name] = new_id()
        measured[item.logical_name] = st.copy_in(
            resolve(source, item.source), folder / item.relative_path
        )
    fault("fsync")
    ctx.fsynced = st.fsync_tree(folder)
    fault("describe")
    when = clock()
    ctx.descriptors = [
        _descriptor(ctx, i, folder, measured[i.logical_name], when) for i in request.items
    ]


def _seal(
    ctx: Context, folder: Path, record: dict[str, Any], fault: Fault, clock: Callable[[], str]
) -> dict[str, Any]:
    """Verify the staging as a reader would, then write the publication record."""
    fault("verify")
    check = verify_bundle(folder, ctx.kinds, ctx.profiles, ctx.ports.describe)
    if not check["ok"]:
        raise ast.ArtifactSetError(check["problems"][0]["code"], check["problems"][0]["message"])
    fault("record")
    evidence = {"directories": ctx.fsynced + 1, "files": len(ctx.descriptors) + 2}
    record.update(
        manifest_sha256=check["manifest_sha256"],
        completed_at=clock(),
        status="PUBLISHED",
        fsync_evidence=evidence,
    )
    st.write_json(folder / st.RECORD, record)
    st.fsync_file(folder)
    return check


def publish(
    document: Any,
    source: Path,
    root: Path,
    ports: Ports,
    registry: tuple[Mapping[str, ast.Kind], Mapping[str, ast.Profile]],
    fault: Fault = lambda step: None,
    clock: Callable[[], str] = now,
) -> dict[str, Any]:
    """Publish the request `document` with files from `source` into `root`."""
    kinds, profiles = registry
    request = ast.parse_request(document, kinds)
    ctx = Context(root, kinds, profiles, ports)
    set_id, staging_id, record_id = new_id(), new_id(), new_id()
    started = clock()
    record: dict[str, Any] = {
        "schema_version": "1.0.0", "publication_record_id": record_id, "artifact_set_id": set_id,
        "staging_locator": f"{st.STAGING}/{staging_id}", "final_locator": set_id,
        "manifest_sha256": ast.ZERO, "started_at": started, "completed_at": started,
    }  # fmt: skip
    with st.locked(root, staging_id) as folder:
        try:
            _stage(ctx, request, source, folder, fault, clock)
            fault("validate")
            _validate(ctx, folder, [dict(i) for i in request.inputs])
            fault("manifest")
            manifest = _manifest(ctx, request, set_id, (staging_id, record_id), clock())
            st.write_json(folder / "manifest.json", manifest)
            check = _seal(ctx, folder, record, fault, clock)
            fault("rename")
            final = root / set_id
            if final.exists():
                raise ast.ArtifactSetError("PUBLICATION_CONFLICT", f"o set {set_id} já existe")
            folder.rename(final)
            st.fsync_file(root)
        except ast.ArtifactSetError as error:
            st.fail(root, staging_id, {**record, "completed_at": clock()}, error)
            raise
        except OSError as error:
            failure = ast.ArtifactSetError("STAGING_FAILED", str(error))
            st.fail(root, staging_id, {**record, "completed_at": clock()}, failure)
            raise failure from error
    (root / st.STAGING / f"{staging_id}.lock").unlink(missing_ok=True)
    fault("readonly")
    st.read_only(final)
    st.fsync_file(root)
    return {
        "ok": True, "artifact_set_id": set_id, "artifact_set_version": request.version,
        "final": set_id, "root_digest": manifest["root_digest"],
        "manifest_sha256": check["manifest_sha256"], "artifacts": len(ctx.descriptors),
        "warnings": ctx.soft,
    }  # fmt: skip
