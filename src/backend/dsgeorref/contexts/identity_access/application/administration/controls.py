"""STORY-0052: drain, its idempotency and the audit query, on the existing BC-002 UoW.

Every call authenticates, re-authorizes server-side and checks throttle eligibility
inside its own UoW. Nothing is cached between calls and every failure denies.
"""

import base64
import binascii
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.identity_access.application.local_identity.access import Access
from dsgeorref.contexts.identity_access.application.local_identity.observations import audit_denial
from dsgeorref.contexts.identity_access.application.local_identity.ports import Store, UnitOfWork
from dsgeorref.contexts.identity_access.application.local_identity.transactions import (
    IdentityTransactions,
)
from dsgeorref.contexts.identity_access.domain.local_identity.administration import (
    ACTIVE,
    INITIAL,
    Drain,
    DrainCommand,
    valid_key,
)
from dsgeorref.contexts.identity_access.domain.local_identity.credentials import uuid7
from dsgeorref.contexts.identity_access.domain.local_identity.models import (
    Denied,
    Principal,
    Record,
)
from dsgeorref.contexts.identity_access.domain.local_identity.policy import (
    AuthorizationPolicy,
    SecurityProfile,
)
from dsgeorref.contexts.identity_access.domain.local_identity.web import Provenance

DRAIN, AUDIT = "post_admin_drain", "get_admin_audit"
MAX_LIMIT, DEFAULT_LIMIT = 200, 100


class AdminAccess(Access):
    """Instance grants: self-service for everyone, administration only for administrators.

    The administrator flag is read from the account row locked by `load` in this UoW.
    It never grants project permissions and a PAT still needs the explicit scope.
    """

    def __init__(
        self,
        uow: UnitOfWork,
        policy: AuthorizationPolicy,
        profile: SecurityProfile,
        self_service: frozenset[str],
        administration: frozenset[str],
    ) -> None:
        super().__init__(uow, policy, profile)
        self.self_service, self.administration = self_service, administration

    def enforce(
        self, store: Store, principal: Principal, action: str, project: UUID | None = None
    ) -> None:
        grants = self.self_service
        if principal.account.administrator is True and project is None:
            grants = grants | self.administration
        policy = replace(self.policy, account_grants={principal.account.id: grants})
        Access(self.uow, policy, self.profile).enforce(store, principal, action, project)


@dataclass(frozen=True)
class AuditFilters:
    after: datetime | None
    actor: UUID | None
    action: str | None
    position: tuple[datetime, UUID] | None

    @classmethod
    def parse(cls, after: Any, actor: Any, action: Any, cursor: Any) -> "AuditFilters":
        if after is not None and (not isinstance(after, datetime) or after.tzinfo is None):
            raise Denied("validation_failed")
        if actor is not None and not isinstance(actor, UUID):
            raise Denied("validation_failed")
        if action is not None and (not isinstance(action, str) or not 0 < len(action) <= 100):
            raise Denied("validation_failed")
        if cursor is not None and not isinstance(cursor, str):
            raise Denied("validation_failed")
        position = decode_cursor(cursor) if cursor is not None else None
        return cls(after, actor, action, position)


class AuditQuery(Protocol):
    def __call__(self, store: Store, filters: AuditFilters, limit: int) -> list[Record]: ...


def encode_cursor(occurred: datetime, audit_id: UUID) -> str:
    raw = f"{occurred.isoformat()}|{audit_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        occurred, _, audit_id = raw.partition("|")
        moment = datetime.fromisoformat(occurred)
        if moment.tzinfo is None:
            raise ValueError("naive cursor")
        return moment, UUID(audit_id)
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise Denied("validation_failed") from error


class AdminControls:
    def __init__(self, tx: IdentityTransactions, audit_query: AuditQuery, policy: str) -> None:
        if not isinstance(tx.access, AdminAccess) or not callable(audit_query):
            raise Denied("internal_error")
        self.tx, self.audit_query, self.policy_version = tx, audit_query, policy

    def _principal(
        self, store: Store, secret: str, kind: str, request: Provenance | None, action: str
    ) -> Principal:
        principal = self.tx.access.load(store, secret, kind)
        if action == "admin_drain:create":
            # Unsafe browser mutation: same-origin provenance and CSRF are mandatory.
            self.tx.browser_guard(principal, request)
        self.tx.access.enforce(store, principal, action)
        return principal

    @audit_denial(DRAIN)
    def drain(
        self,
        secret: str,
        kind: str,
        request: Provenance | None,
        key: str,
        deadline_seconds: Any,
        reason: Any = None,
    ) -> dict[str, str]:
        command = DrainCommand.parse(deadline_seconds, reason)
        key = valid_key(key)
        try:
            return self._drain(secret, kind, request, key, command)
        except Denied as error:
            if error.code != "conflict":
                raise
        # A concurrent request with the same key won the insert; replay its committed result.
        return self._drain(secret, kind, request, key, command)

    def _drain(
        self,
        secret: str,
        kind: str,
        request: Provenance | None,
        key: str,
        command: DrainCommand,
    ) -> dict[str, str]:
        with self.tx.access.uow() as store:
            # Authorization is rechecked before any replay is revealed.
            principal = self._principal(store, secret, kind, request, "admin_drain:create")
            actor = principal.account.id
            self.tx.eligible(store, DRAIN, actor)
            prior = self.tx.request(store, DRAIN, actor, key, command.fingerprint())
            if prior is not None:
                row = store.get("drains", {"id": prior["outcome_id"]})
                if row is None:
                    raise Denied("internal_error")
                return Drain(**row).view()
            # Preflight inside the accepting transaction: a single active drain exists.
            if any(store.rows("drains", {"state": state}) for state in ACTIVE):
                raise Denied("conflict")
            now, correlation = store.now(), uuid7()
            drain = Drain(
                uuid7(),
                actor,
                INITIAL,
                1,
                now + timedelta(seconds=command.deadline_seconds),
                now,
                now,
                self.policy_version,
                correlation,
            )
            store.insert("drains", asdict(drain))
            _drain_outbox(store, drain, now)
            self.tx.finish(store, DRAIN, actor, key, drain.id)
            store.audit(actor, DRAIN, drain.id, "COMMITTED", self.policy_version, correlation)
            return drain.view()

    def transition(self, drain_id: UUID, target: str) -> dict[str, str]:
        """Server-side transition reported by the runtime; redelivery is a no-op."""
        return DrainReports(self.tx.access.uow, self.policy_version).transition(drain_id, target)

    @audit_denial(AUDIT)
    def audit(
        self,
        secret: str,
        kind: str,
        *,
        after: datetime | None = None,
        actor: UUID | None = None,
        action: str | None = None,
        cursor: str | None = None,
        limit: Any = DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
            raise Denied("validation_failed")
        filters = AuditFilters.parse(after, actor, action, cursor)
        with self.tx.access.uow() as store:
            principal = self._principal(store, secret, kind, None, "audit:list")
            self.tx.eligible(store, AUDIT, principal.account.id)
            rows = self.audit_query(store, filters, limit + 1)
            store.audit(
                principal.account.id, AUDIT, None, "COMMITTED", self.policy_version, uuid7()
            )
        page = rows[:limit]
        last = page[-1] if len(rows) > limit else None
        return {
            "items": [
                {
                    "auditId": str(row["id"]),
                    "actorId": str(row["actor_id"]) if row["actor_id"] else None,
                    "action": row["action"],
                    "resource": str(row["target_id"]) if row["target_id"] else "instance",
                    "occurredAt": row["observed_at"].isoformat(),
                    "outcome": row["outcome"].lower(),
                }
                for row in page
            ],
            "page": {
                "nextCursor": encode_cursor(last["observed_at"], last["id"]) if last else None,
                "limit": limit,
            },
        }


def _drain_outbox(store: Store, drain: Drain, now: datetime) -> None:
    store.insert(
        "outbox",
        {
            "id": uuid7(),
            "kind": f"DrainState.{drain.state}",
            "aggregate_id": drain.id,
            "payload": {**drain.view(), "revision": drain.revision},
            "created_at": now,
            "published_at": None,
        },
    )


class DrainReports:
    """Server-side drain reads and transitions for the BC-010 runtime (REQ-WORKER-010).

    No principal: only the composition root holds it. BC-002 stays the single drain
    authority; the reporter can only read the active drain and move it forward.
    """

    def __init__(self, uow: UnitOfWork, policy_version: str) -> None:
        if not callable(uow) or not policy_version:
            raise Denied("internal_error")
        self.uow, self.policy_version = uow, policy_version

    def active(self) -> dict[str, str] | None:
        """The accepted or draining operation, if any; at most one exists."""
        with self.uow() as store:
            for state in sorted(ACTIVE):
                rows = store.rows("drains", {"state": state})
                if rows:
                    return Drain(**rows[0]).view()
            return None

    def transition(self, drain_id: UUID, target: str) -> dict[str, str]:
        with self.uow() as store:
            row = store.get("drains", {"id": drain_id}, lock=True)
            if row is None:
                raise Denied("not_found")
            current = Drain(**row)
            following = current.next(target)
            if following is None:
                return current.view()
            now = store.now()
            following = replace(following, updated_at=now)
            store.update(
                "drains",
                {"id": current.id, "revision": current.revision},
                {
                    "state": following.state,
                    "revision": following.revision,
                    "updated_at": now,
                },
            )
            _drain_outbox(store, following, now)
            store.audit(
                None,
                f"drain_{following.state}",
                following.id,
                "COMMITTED",
                self.policy_version,
                following.correlation_id,
            )
            return following.view()
