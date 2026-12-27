"""BC-003 authorization through BC-002: grants from access.json, evaluated per call."""

from dataclasses import replace
from typing import Any
from uuid import UUID

from dsgeorref.contexts.identity_access.application.local_identity.access import Access
from dsgeorref.contexts.identity_access.application.local_identity.ports import Store
from dsgeorref.contexts.identity_access.application.local_identity.transactions import (
    IdentityTransactions,
)
from dsgeorref.contexts.identity_access.domain.local_identity.credentials import uuid7
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied, Principal
from dsgeorref.contexts.project_workspace.application.catalog.ports import Credential

EDITING_ROLES = frozenset({"owner", "editor"})


class WorkspaceAccess(Access):
    """Extends the instance grants without a project bypass or a grant cache.

    Administrator flag and memberships are read inside the caller's BC-002 UoW.
    """

    def __init__(self, base: Access, document: dict[str, Any]) -> None:
        super().__init__(base.uow, base.policy, base.profile)
        self.self_service = frozenset(getattr(base, "self_service", frozenset()))
        self.administration = frozenset(getattr(base, "administration", frozenset()))
        grants = document["instance_grants"]
        self.for_admin = frozenset(grants["administrator"])
        self.for_everyone = frozenset(grants["any_account"])
        self.for_editors = frozenset(grants["owner_or_editor_of_any_project"])
        self.roles = {
            role: frozenset(items) for role, items in document["project_role_grants"].items()
        }

    def enforce(
        self, store: Store, principal: Principal, action: str, project: UUID | None = None
    ) -> None:
        if project is None:
            grants = self.self_service | self.for_everyone
            if principal.account.administrator is True:
                grants |= self.administration | self.for_admin
            elif action in self.for_editors and self._edits(store, principal):
                grants |= self.for_editors
            policy = replace(self.policy, account_grants={principal.account.id: grants})
        else:
            roles = set(self.policy.role_grants) | set(self.roles)
            merged = {
                role: self.policy.role_grants.get(role, frozenset())
                | self.roles.get(role, frozenset())
                for role in roles
            }
            policy = replace(self.policy, role_grants=merged)
        Access(self.uow, policy, self.profile).enforce(store, principal, action, project)

    def known_actions(self) -> frozenset[str]:
        own = self.for_admin | self.for_everyone | self.for_editors
        return super().known_actions() | own | frozenset().union(*self.roles.values())

    def _edits(self, store: Store, principal: Principal) -> bool:
        rows = store.rows("memberships", {"account_id": principal.account.id})
        return any(row["role"] in EDITING_ROLES for row in rows)


class IdentityAuthorizer:
    """Implements the BC-003 Authorizer port on BC-002 transactions."""

    def __init__(self, tx: IdentityTransactions) -> None:
        if not isinstance(tx.access, WorkspaceAccess):
            raise Denied("internal_error")
        self.tx = tx

    def authorize(
        self, credential: Credential, operation: str, project: UUID | None, *, mutation: bool
    ) -> UUID:
        try:
            with self.tx.access.uow() as store:
                principal = self.tx.access.load(store, credential.secret, credential.kind)
                if mutation:
                    self.tx.browser_guard(principal, credential.request)
                self.tx.access.enforce(store, principal, operation, project)
                self.tx.eligible(store, operation, principal.account.id)
                return principal.account.id
        except Denied as error:
            with self.tx.access.uow() as store:
                store.audit(
                    None,
                    operation,
                    project,
                    "DENIED",
                    self.tx.access.policy.version,
                    uuid7(),
                    reason=error.code,
                )
            raise

    def member_projects(self, account: UUID) -> list[UUID]:
        with self.tx.access.uow() as store:
            mine = [r["project_id"] for r in store.rows("memberships", {"account_id": account})]
            opened = [r["project_id"] for r in store.rows("project_visibility", {"public": True})]
        return [*mine, *(project for project in opened if project not in mine)]

    def standing(self, project: UUID, account: UUID) -> dict[str, str]:
        with self.tx.access.uow() as store:
            key = {"project_id": project}
            opened = store.get("project_visibility", key)
            member = store.get("memberships", {**key, "account_id": account})
        public = opened is not None and opened["public"] is True
        return {
            "visibility": "public" if public else "private",
            "role": member["role"] if member else "viewer",
        }

    def grant_owner(self, project: UUID, account: UUID) -> None:
        """Idempotent: a concurrent grant of the same membership is not an error."""
        try:
            self._grant_owner(project, account)
        except Denied as error:
            if error.code != "conflict":
                raise
            self._grant_owner(project, account)

    def _grant_owner(self, project: UUID, account: UUID) -> None:
        with self.tx.access.uow() as store:
            key = {"project_id": project, "account_id": account}
            if store.get("memberships", key, lock=True) is None:
                store.insert("memberships", {**key, "role": "owner", "revision": 1})
                store.audit(
                    account,
                    "MembershipChanged",
                    project,
                    "COMMITTED",
                    self.tx.access.policy.version,
                    uuid7(),
                )
