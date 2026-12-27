"""Workspace browsing and asset registration (API-003), authorized by BC-002 per call.

Registration streams the source into the content-addressed store outside the
database transaction, then records object, asset and outcome in one transaction.
"""

from pathlib import Path
from typing import Any
from uuid import UUID

from dsgeorref.contexts.project_workspace.domain.catalog.model import (
    CatalogError,
    decode_entry,
    encode_entry,
    host_parts,
    sha256,
)

from . import idempotency
from .ports import Authorizer, Credential, EntryLister, ObjectStore, SourceOpener
from .service import MAX_PAGE, Record, UnitOfWork

OPERATION = "post_projects_projectid_assets"
# Each attempt re-reads committed state, so contention converges in a few rounds.
ATTEMPTS = 3


def asset_view(row: Record) -> dict[str, Any]:
    return {
        "assetId": str(row["id"]),
        "projectId": str(row["project_id"]),
        "sourceEntryId": row["source_entry_id"],
        "sha256": row["sha256"],
        "state": row["state"],
        "revision": row["revision"],
    }


class Workspace:
    def __init__(
        self,
        uow: UnitOfWork,
        access: Authorizer,
        objects: ObjectStore,
        opener: SourceOpener,
        lister: EntryLister,
    ) -> None:
        self.uow, self.access, self.objects = uow, access, objects
        self.opener, self.lister = opener, lister

    def roots(self, credential: Credential) -> list[Record]:
        self.access.authorize(credential, "workspace_root:list", None, mutation=False)
        with self.uow() as store:
            return store.roots()

    def entries(
        self,
        credential: Credential,
        root: UUID,
        parent: str | None,
        after: str | None,
        limit: int,
        kind: str | None = None,
    ) -> tuple[list[Any], str | None]:
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
            raise CatalogError("invalid_input")
        if kind not in (None, "directory", "file"):
            raise CatalogError("invalid_input")
        self.access.authorize(credential, "workspace_entry:list", None, mutation=False)
        host = self._root(root)
        listed = [e for e in self.lister(root, host, parent) if kind in (None, e.kind)]
        if after is not None:
            decode_entry(after)
            listed = [entry for entry in listed if entry.entry_id > after]
        listed.sort(key=lambda entry: entry.entry_id)
        page = listed[:limit]
        return page, page[-1].entry_id if len(listed) > limit else None

    def folder(self, credential: Credential, entry_id: str) -> Path:
        """The folder of an entry, for the server's own work (EPIC-113): it is opened by the
        same guarded way as browsing, and its host path never leaves the server."""
        self.access.authorize(credential, "workspace_entry:list", None, mutation=False)
        root, relative = decode_entry(entry_id)
        host = self._root(root)
        self.lister(root, host, entry_id)
        return Path(host).joinpath(*relative.parts)

    def locate(self, credential: Credential, address: str) -> str:
        """The entry of an address someone typed, in the root it is in."""
        self.access.authorize(credential, "workspace_entry:list", None, mutation=False)
        with self.uow() as store:
            roots = [store.get("workspace_roots", {"id": row["id"]}) for row in store.roots()]
        for root in roots:
            inside = host_parts(root["host_path"], address) if root else None
            if root and inside is not None:
                return encode_entry(root["id"], inside)
        raise CatalogError("root_not_found")

    def register(
        self, credential: Credential, project: UUID, key: str, entry_id: Any, expected: Any
    ) -> Record:
        if expected is not None:
            sha256(expected)
        root, relative = decode_entry(entry_id)
        if not relative.parts:
            raise CatalogError("invalid_entry")
        key = idempotency.key_of(key)
        actor = self.access.authorize(credential, "asset:create", project, mutation=True)
        request = {"entry": entry_id, "expected": expected, "project": str(project)}
        with self.uow() as store:
            earlier = idempotency.prior(store, OPERATION, actor, key, request)
        if earlier is not None:
            return self._asset(earlier)
        host = self._root(root)
        with self.opener(root, host, entry_id) as source:
            stored = self.objects.put(source)
        if expected is not None and stored.sha256 != expected:
            raise CatalogError("hash_mismatch")
        # The copy can be long: authorization is decided again right before the commit.
        self.access.authorize(credential, "asset:create", project, mutation=True)
        origin = (actor, key, request)
        for _attempt in range(ATTEMPTS):
            # A concurrent request may commit first: replay its outcome or adopt its asset.
            with self.uow() as store:
                earlier = idempotency.prior(store, OPERATION, actor, key, request)
            if earlier is not None:
                return self._asset(earlier)
            try:
                return self._record(project, root, entry_id, relative.name, stored, origin)
            except CatalogError as error:
                if error.code != "duplicate":
                    raise
        raise CatalogError("duplicate")

    def _record(
        self,
        project: UUID,
        root: UUID,
        entry_id: str,
        name: str,
        stored: Any,
        origin: tuple[Any, ...],
    ) -> Record:
        actor, key, request = origin
        with self.uow() as store:
            if store.get("projects", {"id": project}) is None:
                raise CatalogError("project_not_found")
            identity = {
                "project_id": project,
                "root_id": root,
                "source_entry_id": entry_id,
                "sha256": stored.sha256,
            }
            row = store.get("assets", identity)
            now = store.now()
            if row is None:
                store.ensure_object(stored.sha256, stored.size_bytes, now)
                row = {
                    "id": store.new_id(),
                    **identity,
                    "display_name": name,
                    "state": "ingesting",
                    "retention": "project",
                    "revision": 1,
                    "created_at": now,
                    "updated_at": now,
                }
                store.insert("assets", row)
                # Content is durable and verified, so the asset is ready in the same commit.
                store.update(
                    "assets",
                    {"id": row["id"], "revision": 1},
                    {"state": "ready", "revision": 2, "updated_at": now},
                )
                row = {**row, "state": "ready", "revision": 2}
                store.insert(
                    "outbox",
                    {
                        "id": store.new_id(),
                        "kind": "AssetReady",
                        "aggregate_id": row["id"],
                        "payload": {"projectId": str(project)},
                        "payload_version": "1",
                        "created_at": now,
                        "published_at": None,
                    },
                )
            idempotency.remember(store, OPERATION, actor, key, request, row["id"])
            return row

    def asset(self, credential: Credential, asset_id: UUID) -> Record:
        row = self._asset(asset_id)
        self.access.authorize(credential, "asset:read", row["project_id"], mutation=False)
        return row

    def _asset(self, asset_id: UUID) -> Record:
        with self.uow() as store:
            row = store.get("assets", {"id": asset_id})
        if row is None:
            raise CatalogError("asset_not_found")
        return row

    def _root(self, root: UUID) -> str:
        with self.uow() as store:
            row = store.get("workspace_roots", {"id": root})
        if row is None:
            raise CatalogError("root_not_found")
        return str(row["host_path"])
