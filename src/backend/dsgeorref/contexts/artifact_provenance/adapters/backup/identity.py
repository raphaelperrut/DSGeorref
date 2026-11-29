"""BC-013 authorization through BC-002: administrator-only grants from access.json."""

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


class ProvenanceAccess(Access):
    """Adds the BC-013 administrator grants and delegates every other decision.

    The administrator flag is read from the account row loaded in the caller's UoW;
    a PAT still needs the explicit scope and no project bypass exists.
    """

    def __init__(self, inner: Access, document: dict[str, Any]) -> None:
        super().__init__(inner.uow, inner.policy, inner.profile)
        self.inner = inner
        self.grants = frozenset(document["instance_grants"]["administrator"])

    def enforce(
        self, store: Store, principal: Principal, action: str, project: UUID | None = None
    ) -> None:
        if action not in self.grants or project is not None:
            self.inner.enforce(store, principal, action, project)
            return
        allowed = self.grants if principal.account.administrator is True else frozenset()
        policy = replace(self.policy, account_grants={principal.account.id: allowed})
        Access(self.uow, policy, self.profile).enforce(store, principal, action, project)

    def known_actions(self) -> frozenset[str]:
        return self.inner.known_actions() | self.grants


class ProvenanceAuthorizer:
    def __init__(self, tx: IdentityTransactions) -> None:
        if not isinstance(tx.access, ProvenanceAccess):
            raise Denied("internal_error")
        self.tx = tx

    def authorize(self, credential: Any, operation: str, *, mutation: bool) -> UUID:
        try:
            with self.tx.access.uow() as store:
                principal = self.tx.access.load(store, credential.secret, credential.kind)
                if mutation:
                    self.tx.browser_guard(principal, credential.request)
                self.tx.access.enforce(store, principal, operation)
                self.tx.eligible(store, operation, principal.account.id)
                return principal.account.id
        except Denied as error:
            with self.tx.access.uow() as store:
                store.audit(
                    None,
                    operation,
                    None,
                    "DENIED",
                    self.tx.access.policy.version,
                    uuid7(),
                    reason=error.code,
                )
            raise
