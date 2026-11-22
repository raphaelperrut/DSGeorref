"""BC-014 authorization through BC-002: `admin_resource:read`, administrators only.

The grant comes from the EPIC-011 administration policy (instance grants for
administrator accounts). Every call is decided by BC-002, which records allowed
decisions; denials are audited here.
"""

from typing import Any
from uuid import UUID

from dsgeorref.contexts.identity_access.application.local_identity.transactions import (
    IdentityTransactions,
)
from dsgeorref.contexts.identity_access.domain.local_identity.credentials import uuid7
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied

READ = "admin_resource:read"


class HardwareAuthorizer:
    def __init__(self, tx: IdentityTransactions) -> None:
        self.tx = tx

    def authorize(self, credential: Any) -> UUID:
        access = self.tx.access
        try:
            with access.uow() as store:
                principal = access.load(store, credential.secret, credential.kind)
                access.enforce(store, principal, READ)
                # BC-002 enforce already records the allowed decision.
                self.tx.eligible(store, READ, principal.account.id)
                return principal.account.id
        except Denied as error:
            with access.uow() as store:
                store.audit(
                    None, READ, None, "DENIED", access.policy.version, uuid7(), reason=error.code
                )
            raise
