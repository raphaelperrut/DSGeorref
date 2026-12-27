"""Own account and the accounts the administrator keeps (EPIC-031, Owner 2026-12-26).

Everything here is for who is in front of a screen: a personal access token is refused. The
INPE e-mail never comes back whole, and a temporary password is shown once, to who made it.
"""

import re
import secrets as random
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from dsgeorref.contexts.identity_access.domain.local_identity.credentials import (
    digest,
    opaque,
    uuid7,
)
from dsgeorref.contexts.identity_access.domain.local_identity.models import (
    Account,
    Denied,
    Principal,
    Record,
    Session,
)
from dsgeorref.contexts.identity_access.domain.local_identity.web import Provenance

from .observations import audit_denial
from .ports import Store
from .throttling import LoginThrottle
from .transactions import IdentityTransactions

USERNAME = re.compile(r"[a-z0-9][a-z0-9._-]{2,59}")
EMAIL = re.compile(r"[^@\s\x00]+@[^@\s\x00]+\.[^@\s\x00]+")
# No letter or digit that is taken for another when read aloud or copied by hand.
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"
MAX_NAME, MAX_EMAIL = 80, 254
STATES = ("active", "inactive", "locked")


@dataclass(frozen=True)
class Caller:
    """A browser session and where its request came from."""

    secret: str
    kind: str
    request: Provenance | None = None
    key: str = ""


def temporary_password() -> str:
    groups = ("".join(random.choice(LETTERS) for _ in range(4)) for _ in range(4))
    return "-".join(groups)


def masked(email: str | None) -> str | None:
    """Enough for its owner to recognise it, not enough for anyone else to use it."""
    if email is None:
        return None
    name, _, host = email.partition("@")
    return f"{name[0]}•••@•••.{host.rpartition('.')[2]}"


class People:
    def __init__(self, tx: IdentityTransactions, throttle: LoginThrottle) -> None:
        self.tx, self.throttle = tx, throttle

    def _principal(self, store: Store, caller: Caller, action: str, change: bool) -> Principal:
        if caller.kind != "session":
            raise Denied("forbidden")
        principal = self.tx.access.load(store, caller.secret, caller.kind)
        if change:
            self.tx.browser_guard(principal, caller.request)
        self.tx.access.enforce(store, principal, action)
        self.tx.eligible(store, action, principal.account.id)
        return principal

    @audit_denial("get_auth_session")
    def me(self, caller: Caller) -> Record:
        """Who is signed in; opening a screen also keeps the session from going idle."""
        if caller.kind != "session":
            raise Denied("forbidden")
        self.tx.access.authenticate(session=caller.secret)
        with self.tx.access.uow() as store:
            principal = self._principal(store, caller, "own_account:read", False)
            return self._own(store, principal, caller.secret)

    def _own(self, store: Store, principal: Principal, secret: str) -> Record:
        account, session = principal.account, principal.credential
        csrf = self.tx.csrf(secret)
        if not isinstance(session, Session) or digest(csrf) != session.csrf_hash:
            raise Denied("unauthorized")  # a session from before this version: sign in again
        profile = _profile(store, account)
        return {
            **_summary(account, profile),
            "temporaryPassword": profile["temporary_password"],
            "inpeEmail": masked(profile["inpe_email"]),
            "expiresAt": session.expires_at.isoformat(),
            "revision": session.revision,
            "csrfToken": csrf,
        }

    @audit_denial("put_auth_account")
    def set_email(self, caller: Caller, email: str | None) -> Record:
        email = email.strip() if email else None
        if email and (len(email) > MAX_EMAIL or not EMAIL.fullmatch(email)):
            raise Denied("validation_failed")
        with self.tx.access.uow() as store:
            principal = self._principal(store, caller, "own_account:update", True)
            actor = principal.account.id
            payload = {"inpeEmail": email}
            if self.tx.request(store, "put_auth_account", actor, caller.key, payload) is None:
                _keep(store, principal.account, inpe_email=email or None)
                self.tx.finish(store, "put_auth_account", actor, caller.key, actor)
                self.tx.observe(store, actor, "AccountEmailChanged", actor)
            return self._own(store, principal, caller.secret)

    @audit_denial("put_auth_password")
    def change_password(self, caller: Caller, current: str, new: str) -> None:
        """The other sessions and the tokens of the account end; this session goes on."""
        payload = {"current": current, "new": new}
        with self.tx.access.uow() as store:
            principal = self._principal(store, caller, "own_account:update", True)
            actor = principal.account.id
            prior = store.get(
                "requests",
                {
                    "operation": "put_auth_password",
                    "principal_id": actor,
                    "key_hash": digest(caller.key),
                },
            )
            if prior is not None:
                self.tx.request(store, "put_auth_password", actor, caller.key, payload)
                return  # the same request again: already done
        self.tx.access.profile.password_eligible(new)
        verified = self._confirm(principal.account, current)
        if self.tx.passwords.verify(new, verified):
            raise Denied("password_policy_failed")
        encoded = self.tx.passwords.hash(new)
        with self.tx.access.uow() as store:
            principal = self._principal(store, caller, "own_account:update", True)
            if principal.account.password_hash != verified:
                raise Denied("conflict")
            self.tx.request(store, "put_auth_password", actor, caller.key, payload)
            _set_password(store, principal.account, encoded)
            _keep(store, principal.account, temporary_password=False)
            self._end_credentials(store, actor, actor, keep=principal.credential.id)
            self.tx.finish(store, "put_auth_password", actor, caller.key, actor)
            self.tx.observe(store, actor, "PasswordChanged", actor)

    def _confirm(self, account: Account, current: str) -> str:
        """The current password, with the login's own limit of wrong ones."""
        failure = None
        with self.tx.access.uow() as store:
            before, now_is, now = self.throttle.begin(store, account.username, "put_auth_password")
            now_is["attempt_count"] += 1
            if now_is["state"] != "open":
                failure = Denied("rate_limited")
            elif not self._matches(current, account.password_hash):
                failure = Denied("invalid_credentials")
            self.throttle.finish(store, before, now_is, now, failure=failure)
        if failure is not None:
            raise Denied(failure.code, observed=True)
        return account.password_hash

    def _matches(self, password: str, encoded: str) -> bool:
        try:
            return self.tx.passwords.verify(password, encoded)
        except Denied as error:
            if error.code == "password_policy_failed":
                return False
            raise

    @audit_denial("get_admin_accounts")
    def accounts(self, caller: Caller) -> list[Record]:
        with self.tx.access.uow() as store:
            self._principal(store, caller, "account:list", False)
            rows = [Account(**r) for s in STATES for r in store.rows("accounts", {"state": s})]
            found = [_summary(account, _profile(store, account)) for account in rows]
        return sorted(found, key=lambda a: (not a["administrator"], a["displayName"].casefold()))

    @audit_denial("post_admin_accounts")
    def create(self, caller: Caller, username: str, display_name: str) -> Record:
        name = display_name.strip()
        if not USERNAME.fullmatch(username) or not 0 < len(name) <= MAX_NAME or "\x00" in name:
            raise Denied("validation_failed")

        def make(store: Store, encoded: str) -> Account:
            if store.get("accounts", {"username": username}):
                raise Denied("conflict")
            account = Account(uuid7(), username, encoded, digest(opaque()))
            store.insert("accounts", asdict(account))
            _keep(store, account, display_name=name, temporary_password=True)
            return account

        payload = {"username": username, "displayName": name}
        return self._issue(caller, ("post_admin_accounts", "account:create"), payload, make)

    @audit_denial("post_admin_accounts_accountid_password")
    def reset(self, caller: Caller, target: UUID) -> Record:
        """A new temporary password for someone else; who forgot their own asks for one."""

        def make(store: Store, encoded: str) -> Account:
            row = store.get("accounts", {"id": target}, lock=True)
            if row is None:
                raise Denied("not_found")
            account = Account(**row)
            if account.administrator:  # changes it in the own account, or recovers on the server
                raise Denied("forbidden")
            _set_password(store, account, encoded)
            _keep(store, account, temporary_password=True)
            self._end_credentials(store, target, target)
            return account

        operation = "post_admin_accounts_accountid_password"
        return self._issue(
            caller, (operation, "account:reset_password"), {"account": str(target)}, make
        )

    def _issue(
        self,
        caller: Caller,
        operation: tuple[str, str],
        payload: Record,
        make: Callable[[Store, str], Account],
    ) -> Record:
        password = temporary_password()
        encoded = self.tx.passwords.hash(password)
        name, action = operation
        with self.tx.access.uow() as store:
            actor = self._principal(store, caller, action, True).account.id
            if self.tx.request(store, name, actor, caller.key, payload) is not None:
                raise Denied("conflict")  # done before: its password was shown only then
            account = make(store, encoded)
            self.tx.finish(store, name, actor, caller.key, account.id)
            self.tx.observe(store, actor, name, account.id)
            summary = _summary(account, _profile(store, account))
        return {"account": summary, "password": password}

    def _end_credentials(
        self, store: Store, actor: UUID, account: UUID, keep: UUID | None = None
    ) -> None:
        for table, event in (("sessions", "SessionRevoked"), ("tokens", "revoke")):
            for row in store.rows(table, {"account_id": account, "state": "active"}):
                if row["id"] == keep:
                    continue
                change = {"state": "revoked", "revision": row["revision"] + 1}
                store.update(table, {"id": row["id"]}, change)
                self.tx.observe(store, actor, event, row["id"])


def _summary(account: Account, profile: Record) -> dict[str, Any]:
    return {
        "userId": str(account.id),
        "username": account.username,
        "displayName": profile["display_name"],
        "administrator": account.administrator,
    }


def _profile(store: Store, account: Account) -> Record:
    """An account from before the screens has no profile yet: its user name is its name."""
    return store.get("profiles", {"account_id": account.id}) or {
        "account_id": account.id,
        "display_name": account.username[:MAX_NAME],
        "inpe_email": None,
        "temporary_password": False,  # nosec B105
        "revision": 0,
    }


def _keep(store: Store, account: Account, **changes: Any) -> None:
    before = _profile(store, account)
    after = {**before, **changes, "revision": before["revision"] + 1}
    if before["revision"] == 0:
        store.insert("profiles", after)
    else:
        store.update("profiles", {"account_id": account.id, "revision": before["revision"]}, after)


def _set_password(store: Store, account: Account, encoded: str) -> None:
    store.update(
        "accounts",
        {"id": account.id, "revision": account.revision},
        {"password_hash": encoded, "revision": account.revision + 1},
    )
