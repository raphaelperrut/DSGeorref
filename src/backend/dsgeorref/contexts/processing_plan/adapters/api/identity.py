"""BC-004 authorization through BC-002: project role grants from access.json (EPIC-029).

Plan actions are decided only on the project of the plan, by the caller's membership role,
with no administrator bypass. Every other action (`capability:list` among them, an
administrator grant of the BC-002 administration policy) is delegated to the access it
wraps, so the workspace, provenance and jobs grants keep working.
"""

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


class PlanningAccess(Access):
    def __init__(self, inner: Access, document: dict[str, Any]) -> None:
        super().__init__(inner.uow, inner.policy, inner.profile)
        self.inner = inner
        self.roles = {
            role: frozenset(items) for role, items in document["project_role_grants"].items()
        }
        self.actions = frozenset().union(*self.roles.values())

    def enforce(
        self, store: Store, principal: Principal, action: str, project: UUID | None = None
    ) -> None:
        if action not in self.actions:
            self.inner.enforce(store, principal, action, project)
            return
        if project is None:
            raise Denied("forbidden")
        policy = replace(self.policy, account_grants={}, role_grants=self.roles)
        Access(self.uow, policy, self.profile).enforce(store, principal, action, project)

    def known_actions(self) -> frozenset[str]:
        return self.inner.known_actions() | self.actions


class PlanningAuthorizer:
    """Implements the BC-004 `Authorizer` port on BC-002 transactions; denials are audited."""

    def __init__(self, tx: IdentityTransactions) -> None:
        if not isinstance(tx.access, PlanningAccess):
            raise Denied("internal_error")
        self.tx = tx

    def _audit(self, operation: str, project: UUID | None, error: Denied) -> None:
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

    def authenticate(self, credential: Any) -> UUID:
        try:
            with self.tx.access.uow() as store:
                return self.tx.access.load(store, credential.secret, credential.kind).account.id
        except Denied as error:
            self._audit("authenticate", None, error)
            raise

    def authorize(
        self, credential: Any, operation: str, project: UUID | None, *, mutation: bool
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
            self._audit(operation, project, error)
            raise
