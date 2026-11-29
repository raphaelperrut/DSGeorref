"""BC-003 catalog use cases on an explicit Unit of Work (REQ-RUN-003, REQ-RUN-005).

Authorization is not decided here: HTTP composition (Lote 2) calls BC-002 before
each use case. Every mutation writes its outbox event in the same transaction.
"""

import hashlib
import json
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from typing import Any, Protocol, cast
from uuid import UUID

from dsgeorref.contexts.project_workspace.domain.catalog.model import (
    ASSET_TRANSITIONS,
    SET_TRANSITIONS,
    ArtifactItem,
    CatalogError,
    LineageParent,
    decode_entry,
    sha256,
    transition,
)

Record = dict[str, Any]
MAX_PAGE = 200


class CatalogStore(Protocol):
    def now(self) -> datetime: ...
    def new_id(self) -> UUID: ...
    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None: ...
    def insert(self, table: str, record: Record) -> None: ...
    def ensure_object(self, digest: str, size_bytes: int, at: datetime) -> None: ...
    def update(self, table: str, key: Record, changes: Record) -> None: ...
    def page_assets(
        self, project: UUID, prefix: str | None, after: tuple[datetime, UUID] | None, limit: int
    ) -> list[Record]: ...
    def stale_sets(self, before: datetime) -> list[Record]: ...
    def roots(self) -> list[Record]: ...
    def page_projects(
        self, ids: list[UUID], after: tuple[datetime, UUID] | None, limit: int
    ) -> list[Record]: ...


UnitOfWork = Callable[[], AbstractContextManager[CatalogStore]]


def manifest_digest(items: Sequence[ArtifactItem]) -> str:
    """SHA-256 over canonical JSON of the sorted items (SPEC-001 style, UTF-8)."""
    canonical = json.dumps(
        {
            "items": sorted(
                ({"mediaType": i.media_type, "name": i.name, "sha256": i.sha256} for i in items),
                key=lambda row: row["name"],
            ),
            "version": "1",
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


class Catalog:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    def ingest(
        self, project: UUID, root: UUID, entry_id: str, name: str, digest: str, size: int
    ) -> Record:
        """Record a measured source as an `ingesting` asset; same content is idempotent."""
        sha256(digest)
        if not name or type(size) is not int or size < 0:
            raise CatalogError("invalid_input")
        if decode_entry(entry_id)[0] != root:
            raise CatalogError("invalid_entry")
        with self.uow() as store:
            self._project(store, project)
            if store.get("workspace_roots", {"id": root}) is None:
                raise CatalogError("root_not_found")
            key = {
                "project_id": project,
                "root_id": root,
                "source_entry_id": entry_id,
                "sha256": digest,
            }
            prior = store.get("assets", key)
            if prior is not None:
                return prior
            now = store.now()
            store.ensure_object(digest, size, now)
            asset = {
                "id": store.new_id(),
                **key,
                "display_name": name,
                "state": "ingesting",
                "retention": "project",
                "revision": 1,
                "created_at": now,
                "updated_at": now,
            }
            store.insert("assets", asset)
            asset_id = cast(UUID, asset["id"])
            self._event(store, "AssetIngesting", asset_id, {"projectId": str(project)}, now)
            return asset

    def settle_asset(self, asset_id: UUID, revision: int, target: str) -> Record:
        with self.uow() as store:
            asset = store.get("assets", {"id": asset_id}, lock=True)
            if asset is None:
                raise CatalogError("asset_not_found")
            if asset["revision"] != revision:
                raise CatalogError("transition_not_allowed")
            transition(ASSET_TRANSITIONS, asset["state"], target)
            now = store.now()
            changes = {"state": target, "revision": revision + 1, "updated_at": now}
            store.update("assets", {"id": asset_id, "revision": revision}, changes)
            self._event(store, f"Asset{target.capitalize()}", asset_id, {"state": target}, now)
            return {**asset, **changes}

    def search(
        self, project: UUID, prefix: str | None, cursor: tuple[datetime, UUID] | None, limit: int
    ) -> list[Record]:
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
            raise CatalogError("invalid_input")
        if prefix is not None and (not isinstance(prefix, str) or not 0 < len(prefix) <= 160):
            raise CatalogError("invalid_input")
        with self.uow() as store:
            self._project(store, project)
            return store.page_assets(project, prefix, cursor, limit)

    def publish(
        self,
        project: UUID,
        items: Sequence[ArtifactItem],
        lineage: Sequence[LineageParent],
        *,
        fail_after_items: Callable[[], None] | None = None,
    ) -> Record:
        """Stage, attach and publish in one transaction: all of it or nothing (REQ-ART-003)."""
        if not items or len({item.name for item in items}) != len(items):
            raise CatalogError("invalid_input")
        with self.uow() as store:
            self._project(store, project)
            now, set_id = store.now(), store.new_id()
            self._stage(store, project, set_id, now, items, lineage)
            if fail_after_items is not None:
                fail_after_items()  # Fault-injection seam for the atomicity tests.
            digest = manifest_digest(items)
            transition(SET_TRANSITIONS, "staging", "published")
            store.update(
                "artifact_sets",
                {"id": set_id, "revision": 1},
                {
                    "state": "published",
                    "manifest_sha256": digest,
                    "revision": 2,
                    "updated_at": now,
                    "published_at": now,
                },
            )
            self._event(
                store,
                "ArtifactSetPublished",
                set_id,
                {"projectId": str(project), "manifestSha256": digest},
                now,
            )
            return {"id": set_id, "state": "published", "manifest_sha256": digest}

    def _stage(
        self,
        store: CatalogStore,
        project: UUID,
        set_id: UUID,
        now: datetime,
        items: Sequence[ArtifactItem],
        lineage: Sequence[LineageParent],
    ) -> None:
        store.insert(
            "artifact_sets",
            {
                "id": set_id,
                "project_id": project,
                "state": "staging",
                "manifest_sha256": None,
                "retention": "project",
                "revision": 1,
                "created_at": now,
                "updated_at": now,
                "published_at": None,
            },
        )
        for item in items:
            if store.get("objects", {"sha256": item.sha256}) is None:
                raise CatalogError("invalid_input")
            store.insert(
                "artifact_items",
                {
                    "artifact_set_id": set_id,
                    "project_id": project,
                    "name": item.name,
                    "media_type": item.media_type,
                    "sha256": item.sha256,
                },
            )
        for parent in lineage:
            store.insert(
                "lineage_edges",
                {
                    "project_id": project,
                    "child_set_id": set_id,
                    "parent_kind": parent.kind,
                    "parent_id": parent.id,
                    "relation": parent.relation,
                },
            )

    def recover(self, older_than: timedelta) -> list[UUID]:
        """Fail staging sets left by an interrupted multi-step publication."""
        with self.uow() as store:
            now = store.now()
            failed = []
            for row in store.stale_sets(now - older_than):
                transition(SET_TRANSITIONS, row["state"], "failed")
                store.update(
                    "artifact_sets",
                    {"id": row["id"], "revision": row["revision"]},
                    {"state": "failed", "revision": row["revision"] + 1, "updated_at": now},
                )
                self._event(store, "ArtifactSetFailed", row["id"], {"reason": "recovered"}, now)
                failed.append(row["id"])
            return failed

    def _project(self, store: CatalogStore, project: UUID) -> None:
        if not isinstance(project, UUID) or store.get("projects", {"id": project}) is None:
            raise CatalogError("project_not_found")

    def _event(
        self, store: CatalogStore, kind: str, aggregate: UUID, payload: Record, at: datetime
    ) -> None:
        store.insert(
            "outbox",
            {
                "id": store.new_id(),
                "kind": kind,
                "aggregate_id": aggregate,
                "payload": payload,
                "payload_version": "1",
                "created_at": at,
                "published_at": None,
            },
        )
