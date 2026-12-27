"""Who sees a project and who works in it, decided by its owner (EPIC-033, Owner 2026-12-26).

A project is private until its owner opens it. Open, everyone who signs in reads it, as a
viewer; only who is in the list changes it. The whole list is said at once: what the screen
shows when it is saved is what stays.
"""

from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID

from dsgeorref.contexts.identity_access.domain.local_identity.models import (
    Account,
    Denied,
    Record,
)

from .observations import audit_denial
from .people import Caller, _profile
from .ports import Store
from .transactions import IdentityTransactions

GRANTED = ("editor", "viewer")
PUBLIC, PRIVATE = "public", "private"
MAX_PEOPLE = 200
CHANGE = "put_projects_projectid_access"


class Sharing:
    def __init__(
        self, tx: IdentityTransactions, project_exists: Callable[[Store, UUID], bool]
    ) -> None:
        self.tx, self.project_exists = tx, project_exists

    def _owner(self, store: Store, caller: Caller, project: UUID, *, change: bool) -> UUID:
        if caller.kind != "session":
            raise Denied("forbidden")
        principal = self.tx.access.load(store, caller.secret, caller.kind)
        if change:
            self.tx.browser_guard(principal, caller.request)
        self.tx.access.enforce(store, principal, "project_member:create", project)
        if self.project_exists(store, project) is not True:
            raise Denied("not_found")
        self.tx.eligible(store, "project_member:create", principal.account.id)
        return principal.account.id

    @audit_denial("get_people")
    def people(self, caller: Caller) -> list[Record]:
        """The names a project can be shared with: neither the user name nor the e-mail. Two
        people of the same name are told apart by the user name, that only then appears."""
        if caller.kind != "session":
            raise Denied("forbidden")
        with self.tx.access.uow() as store:
            principal = self.tx.access.load(store, caller.secret, caller.kind)
            self.tx.access.enforce(store, principal, "person:list")
            self.tx.eligible(store, "person:list", principal.account.id)
            rows = [Account(**row) for row in store.rows("accounts", {"state": "active"})]
            named = [(account, _profile(store, account)["display_name"]) for account in rows]
        names = [name for _account, name in named]
        found = []
        for account, name in named:
            shown = name if names.count(name) == 1 else f"{name} ({account.username})"
            found.append({"userId": str(account.id), "displayName": shown})
        return sorted(found, key=lambda person: person["displayName"].casefold())

    @audit_denial("get_projects_projectid_access")
    def view(self, caller: Caller, project: UUID) -> Record:
        with self.tx.access.uow() as store:
            self._owner(store, caller, project, change=False)
            return _shown(store, project)

    @audit_denial(CHANGE)
    def change(
        self, caller: Caller, project: UUID, visibility: str, members: Sequence[tuple[UUID, str]]
    ) -> Record:
        wanted = dict(members)
        if visibility not in (PUBLIC, PRIVATE) or len(members) > MAX_PEOPLE:
            raise Denied("validation_failed")
        if len(wanted) != len(members) or not set(wanted.values()) <= set(GRANTED):
            raise Denied("validation_failed")
        payload = {"project": str(project), "visibility": visibility,
                   "members": {str(k): v for k, v in wanted.items()}}  # fmt: skip
        with self.tx.access.uow() as store:
            actor = self._owner(store, caller, project, change=True)
            if self.tx.request(store, CHANGE, actor, caller.key, payload) is None:
                self._people(store, actor, project, wanted)
                self._visibility(store, actor, project, visibility == PUBLIC)
                self.tx.finish(store, CHANGE, actor, caller.key, project)
            return _shown(store, project)

    def _people(self, store: Store, actor: UUID, project: UUID, wanted: dict[UUID, str]) -> None:
        now = {row["account_id"]: row for row in store.rows("memberships", {"project_id": project})}
        for account, row in now.items():
            if row["role"] == "owner":  # an owner stays: the list is of the other people
                if account in wanted:
                    raise Denied("validation_failed")
            elif account not in wanted:
                store.delete("memberships", {"project_id": project, "account_id": account})
                self.tx.observe(store, actor, "MembershipRemoved", account)
        for account, role in wanted.items():
            found = store.get("accounts", {"id": account})
            if found is None or found["state"] != "active":
                raise Denied("not_found")
            key = {"project_id": project, "account_id": account}
            held = now.get(account)
            if held is None:
                store.insert("memberships", {**key, "role": role, "revision": 1})
            elif held["role"] != role:
                change = {"role": role, "revision": held["revision"] + 1}
                store.update("memberships", key, change)
            else:
                continue
            self.tx.observe(store, actor, "MembershipChanged", account)

    def _visibility(self, store: Store, actor: UUID, project: UUID, public: bool) -> None:
        row = store.get("project_visibility", {"project_id": project}, lock=True)
        if (row["public"] if row else False) == public:
            return
        if row is None:
            store.insert(
                "project_visibility", {"project_id": project, "public": public, "revision": 1}
            )
        else:
            change = {"public": public, "revision": row["revision"] + 1}
            store.update("project_visibility", {"project_id": project}, change)
        self.tx.observe(store, actor, "ProjectOpened" if public else "ProjectClosed", project)


def _shown(store: Store, project: UUID) -> dict[str, Any]:
    open_to_all = store.get("project_visibility", {"project_id": project})
    members = []
    for row in store.rows("memberships", {"project_id": project}):
        account = store.get("accounts", {"id": row["account_id"]})
        if row["role"] == "owner" or account is None:
            continue
        name = _profile(store, Account(**account))["display_name"]
        members.append({"userId": str(row["account_id"]), "displayName": name, "role": row["role"]})
    return {
        "visibility": PUBLIC if open_to_all and open_to_all["public"] else PRIVATE,
        "members": sorted(members, key=lambda m: m["displayName"].casefold()),
    }
