"""BC-010 authorization through BC-002: project role grants from access.json (EPIC-017).

Job actions are decided only on the project of the job, by the caller's membership role,
with no administrator bypass. The instance actions (EPIC-019 `admin_governor:read`,
EPIC-068 `job_priority:update`) are granted only to administrator accounts, without a
project. Every other action is delegated to the access it wraps, so the workspace and
provenance grants keep working.
"""

from collections.abc import Iterable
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


class JobsAccess(Access):
    def __init__(self, inner: Access, document: dict[str, Any]) -> None:
        super().__init__(inner.uow, inner.policy, inner.profile)
        self.inner = inner
        self.roles = {
            role: frozenset(items) for role, items in document["project_role_grants"].items()
        }
        self.actions = frozenset().union(*self.roles.values())
        self.instance = frozenset(document["instance_grants"]["administrator"])
        self.everyone = frozenset(document["instance_grants"]["any_account"])

    def enforce(
        self, store: Store, principal: Principal, action: str, project: UUID | None = None
    ) -> None:
        if action in self.instance and project is None:
            allowed = self.instance if principal.account.administrator is True else frozenset()
            policy = replace(self.policy, account_grants={principal.account.id: allowed})
            Access(self.uow, policy, self.profile).enforce(store, principal, action, None)
            return
        if action in self.everyone and project is None:
            policy = replace(self.policy, account_grants={principal.account.id: self.everyone})
            Access(self.uow, policy, self.profile).enforce(store, principal, action, None)
            return
        if action not in self.actions:
            self.inner.enforce(store, principal, action, project)
            return
        if project is None:
            raise Denied("forbidden")
        policy = replace(self.policy, account_grants={}, role_grants=self.roles)
        Access(self.uow, policy, self.profile).enforce(store, principal, action, project)

    def known_actions(self) -> frozenset[str]:
        return self.inner.known_actions() | self.actions | self.instance | self.everyone


class JobsAuthorizer:
    """Implements the BC-010 `Authorizer` port on BC-002 transactions; denials are audited."""

    def __init__(self, tx: IdentityTransactions) -> None:
        if not isinstance(tx.access, JobsAccess):
            raise Denied("internal_error")
        self.tx = tx

    def authenticate(self, credential: Any) -> UUID:
        """Who calls, before anything is read; a bad credential is audited and refused."""
        try:
            with self.tx.access.uow() as store:
                return self.tx.access.load(store, credential.secret, credential.kind).account.id
        except Denied as error:
            with self.tx.access.uow() as store:
                store.audit(
                    None,
                    "authenticate",
                    None,
                    "DENIED",
                    self.tx.access.policy.version,
                    uuid7(),
                    reason=error.code,
                )
            raise

    def authorize_instance(
        self, credential: Any, operation: str, *, mutation: bool = False
    ) -> UUID:
        return self.authorize(credential, operation, None, mutation=mutation)

    def permitted(self, credential: Any, project: UUID, actions: Iterable[str]) -> frozenset[str]:
        """The actions the caller may run on the project, or on the instance (EPIC-069).

        The same decision as `authorize`, for a list the caller only looks at: a denial here is
        not a refused request, so it is not audited. Running an action still is authorized."""
        access = self.tx.access
        if not isinstance(access, JobsAccess):
            raise Denied("internal_error")
        allowed = set()
        with access.uow() as store:
            principal = access.load(store, credential.secret, credential.kind)
            for action in actions:
                scope = None if action in access.instance else project
                try:
                    access.enforce(store, principal, action, scope)
                    self.tx.eligible(store, action, principal.account.id)
                except Denied:
                    continue
                allowed.add(action)
        return frozenset(allowed)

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
