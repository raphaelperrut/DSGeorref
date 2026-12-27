"""Project use cases for API-002 (post/get/list/patch), authorized by BC-002 per call."""

from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID

from dsgeorref.contexts.project_workspace.domain.catalog.model import CatalogError, PhotoDefaults

from . import idempotency
from .ports import Authorizer, Credential
from .service import MAX_PAGE, Record, UnitOfWork

NAME, DESCRIPTION = 160, 2000


def _text(value: Any, limit: int, *, required: bool) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise CatalogError("invalid_input")
    return value


def _defaults(value: Any) -> dict[str, Any]:
    """The three together or none of them: half of it would only be asked again."""
    if value is None:
        return {"photo_type": None, "gsd_m": None, "decade": None}
    if not isinstance(value, dict) or set(value) != {"photoType", "gsdMeters", "decade"}:
        raise CatalogError("invalid_input")
    given = PhotoDefaults(value["photoType"], value["gsdMeters"], value["decade"])
    return {"photo_type": given.photo_type, "gsd_m": float(given.gsd_m), "decade": given.decade}


def view(row: Record) -> dict[str, Any]:
    data = {
        "projectId": str(row["id"]),
        "name": row["name"],
        "defaults": {
            "photoType": row["photo_type"],
            "gsdMeters": row["gsd_m"],
            "decade": row["decade"],
        }
        if row["photo_type"]
        else None,
        "visibility": row["visibility"],
        "role": row["role"],
        "revision": row["revision"],
        "createdAt": row["created_at"].isoformat(),
        "updatedAt": row["updated_at"].isoformat(),
    }
    if row["description"] is not None:
        data["description"] = row["description"]
    return data


class Projects:
    def __init__(self, uow: UnitOfWork, access: Authorizer) -> None:
        self.uow, self.access = uow, access
        # What else goes with a project: whoever keeps it says whether nothing was left, or
        # refuses. (project, who deletes it, also the files on the disk)
        self.leaving: Callable[[UUID, UUID, bool], bool] = lambda _project, _actor, _files: True

    def create(
        self,
        credential: Credential,
        key: str,
        name: Any,
        description: Any = None,
        defaults: Any = None,
    ) -> Record:
        payload = {
            "name": _text(name, NAME, required=True),
            "description": _text(description, DESCRIPTION, required=False),
        }
        if defaults is not None:  # an older request, without them, keeps its own key
            payload |= _defaults(defaults)
        key = idempotency.key_of(key)
        actor = self.access.authorize(credential, "project:create", None, mutation=True)
        try:
            row = self._create(actor, key, payload)
        except CatalogError as error:
            if error.code != "duplicate":
                raise
            # A concurrent identical request committed first: replay its project.
            row = self._create(actor, key, payload)
        # The creator becomes owner in BC-002; a retry with the same key completes it.
        self.access.grant_owner(row["id"], actor)
        return self._seen(actor, row)

    def _seen(self, actor: UUID, row: Record) -> Record:
        """The project with who sees it and what the caller is in it (BC-002 decides both)."""
        return {**row, **self.access.standing(row["id"], actor)}

    def _create(self, actor: UUID, key: str, payload: dict[str, Any]) -> Record:
        with self.uow() as store:
            earlier = idempotency.prior(store, "post_projects", actor, key, payload)
            if earlier is not None:
                found = store.get("projects", {"id": earlier})
                if found is None:
                    raise CatalogError("authority_unavailable")
                return found
            now = store.now()
            row = {
                "id": store.new_id(),
                **_defaults(None),
                **payload,
                "revision": 1,
                "created_at": now,
                "updated_at": now,
            }
            store.insert("projects", row)
            store.insert(
                "outbox",
                {
                    "id": store.new_id(),
                    "kind": "ProjectCreated",
                    "aggregate_id": row["id"],
                    "payload": {"by": str(actor)},
                    "payload_version": "1",
                    "created_at": now,
                    "published_at": None,
                },
            )
            idempotency.remember(store, "post_projects", actor, key, payload, row["id"])
            return row

    def get(self, credential: Credential, project: UUID) -> Record:
        actor = self.access.authorize(credential, "project:read", project, mutation=False)
        with self.uow() as store:
            row = store.get("projects", {"id": project})
        if row is None:
            raise CatalogError("project_not_found")
        return self._seen(actor, row)

    def list(
        self, credential: Credential, cursor: tuple[datetime, UUID] | None, limit: int
    ) -> list[Record]:
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
            raise CatalogError("invalid_input")
        actor = self.access.authorize(credential, "project:list", None, mutation=False)
        ids = self.access.member_projects(actor)
        if not ids:
            return []
        with self.uow() as store:
            rows = store.page_projects(ids, cursor, limit)
        return [self._seen(actor, row) for row in rows]

    def update(
        self,
        credential: Credential,
        project: UUID,
        key: str,
        revision: int,
        changes: dict[str, Any],
    ) -> Record:
        if not changes or set(changes) - {"name", "description", "defaults"}:
            raise CatalogError("invalid_input")
        payload: dict[str, Any] = {
            field: _text(value, NAME if field == "name" else DESCRIPTION, required=field == "name")
            for field, value in changes.items()
            if field != "defaults"
        }
        if "defaults" in changes:
            payload |= _defaults(changes["defaults"])
        key = idempotency.key_of(key)
        actor = self.access.authorize(credential, "project:update", project, mutation=True)
        request = {**payload, "revision": revision, "project": str(project)}
        with self.uow() as store:
            if idempotency.prior(store, "patch_projects_projectid", actor, key, request):
                row = store.get("projects", {"id": project})
                if row is None:
                    raise CatalogError("authority_unavailable")
                return self._seen(actor, row)
            row = store.get("projects", {"id": project}, lock=True)
            if row is None:
                raise CatalogError("project_not_found")
            if row["revision"] != revision:
                raise CatalogError("transition_not_allowed")
            now = store.now()
            update = {**payload, "revision": revision + 1, "updated_at": now}
            store.update("projects", {"id": project, "revision": revision}, update)
            store.insert(
                "outbox",
                {
                    "id": store.new_id(),
                    "kind": "ProjectUpdated",
                    "aggregate_id": project,
                    "payload": {"revision": revision + 1},
                    "payload_version": "1",
                    "created_at": now,
                    "published_at": None,
                },
            )
            idempotency.remember(store, "patch_projects_projectid", actor, key, request, project)
            return self._seen(actor, {**row, **update})

    def delete(self, credential: Credential, project: UUID, *, files: bool) -> bool:
        """The project and its lots leave every screen; True when nothing of the files that
        were to be deleted was left. Refused while a lot of it runs or waits."""
        actor = self.access.authorize(credential, "project:delete", project, mutation=True)
        with self.uow() as store:
            row = store.get("projects", {"id": project}, lock=True)
            if row is None:
                raise CatalogError("project_not_found")
            clean = self.leaving(project, actor, files)
            now = store.now()
            changes = {
                "deleted_at": now,
                "deleted_by": actor,
                "revision": row["revision"] + 1,
                "updated_at": now,
            }
            store.update("projects", {"id": project, "revision": row["revision"]}, changes)
            store.insert(
                "outbox",
                {
                    "id": store.new_id(),
                    "kind": "ProjectDeleted",
                    "aggregate_id": project,
                    "payload": {"by": str(actor)},
                    "payload_version": "1",
                    "created_at": now,
                    "published_at": None,
                },
            )
        return clean
