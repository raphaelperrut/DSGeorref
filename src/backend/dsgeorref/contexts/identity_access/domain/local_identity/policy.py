"""Explicit versioned policy and bounded calibration; no production defaults."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from math import isfinite
from uuid import UUID

from .models import Denied, PersonalAccessToken, Principal, ProjectMembership

ROLES = frozenset({"owner", "editor", "reviewer", "viewer"})
PUBLIC_ACTIONS = frozenset(
    {
        "instance:bootstrap",
        "session:create",
        "session:revoke",
        "token:create",
        "oidc:callback",
        "project_member:list",
        "project_member:create",
        "authorization:check",
        # EPIC-011 instance administration (policy 1.2.0): granted only to administrator accounts.
        "admin_health:read",
        "admin_readiness:read",
        "admin_resource:read",
        "admin_drain:create",
        "audit:list",
        "capability:list",
        # EPIC-012 projects, workspace and assets (BC-003 access.json 1.0.0).
        "project:list",
        "project:create",
        "project:read",
        "project:update",
        "project:delete",
        "workspace_root:list",
        "workspace_entry:list",
        "asset:create",
        "asset:read",
        # EPIC-013 backup/restore (BC-013 access.json 1.0.0).
        "backup:create",
        "restore:validate",
        # EPIC-017 REST of jobs (BC-010 access.json 1.0.0): project role grants only.
        "job:create",
        "job:read",
        "job:cancel",
        "job:resume",
        "job_event:list",
        # EPIC-018 batch control (BC-010 access.json 1.1.0).
        "job:pause",
        "job_item:list",
        "job_item:cancel",
        # EPIC-019 Resource Governor state: administrators only (BC-010 access.json 1.2.0).
        "admin_governor:read",
        # EPIC-068 job priority override: administrators only (BC-010 access.json 1.4.0).
        "job_priority:update",
        # EPIC-068 project quotas: administrators only (BC-010 access.json 1.5.0).
        "project_quota:update",
        # EPIC-029 ProcessingPlans (BC-004 access.json 1.0.0): project role grants only.
        "processing_plan:create",
        "processing_plan:read",
        "processing_plan:preview",
        # EPIC-031 screens (administration policy 1.3.0): the own account, for everybody;
        # accounts and server, for administrators. A browser session only, never a token.
        "own_account:read",
        "own_account:update",
        "person:list",  # EPIC-033: the names a project can be shared with
        "account:list",
        "account:create",
        "account:reset_password",
        "server:read",
        "server:update",
        # EPIC-113 the queue of lots (BC-010 access.json 1.11.0).
        "lot:create",
        "lot:read",
        "lot:cancel",
        "lot:delete",
        "lot:review",
        "lot_queue:read",
        "lot_queue:cancel",
        "lot_history:read",
        "lot_history:read_all",
    }
)
# Actions granted only by a role on a project (the project_role_grants of BC-002, BC-003
# and BC-010). On a personal access token without a project such a scope only limits the
# token: each call is decided by the caller's current role on the project of the resource
# (EPIC-020, Owner decision of 2026-11-29 on #179). The token never can more than its user.
PROJECT_ACTIONS = frozenset(
    {
        "project_member:list",
        "project_member:create",
        "project:read",
        "project:update",
        "project:delete",
        "asset:create",
        "asset:read",
        "job:create",
        "job:read",
        "job:cancel",
        "job:resume",
        "job:pause",
        "job_event:list",
        "job_item:list",
        "job_item:cancel",
        "lot:create",
        "lot:read",
        "lot:cancel",
        "lot:delete",
        "lot:review",
        "processing_plan:create",
        "processing_plan:read",
        "processing_plan:preview",
    }
)


@dataclass(frozen=True)
class SecurityProfile:
    version: str
    benchmark: str
    approved: bool
    memory_kib: int
    iterations: int
    lanes: int
    hash_concurrency: int
    min_password_length: int
    max_password_bytes: int
    session_absolute: timedelta
    session_idle: timedelta
    pat_lifetime: timedelta
    oidc_lifetime: timedelta
    io_timeout: float
    development: bool = False

    def validate(self) -> None:
        self._validate_provenance()
        numbers = (
            self.memory_kib,
            self.iterations,
            self.lanes,
            self.hash_concurrency,
            self.min_password_length,
            self.max_password_bytes,
        )
        times = (self.session_absolute, self.session_idle, self.pat_lifetime, self.oidc_lifetime)
        if any(type(n) is not int or n <= 0 for n in numbers):
            raise Denied("internal_error")
        if self.memory_kib < 8 * self.lanes or self.max_password_bytes < self.min_password_length:
            raise Denied("internal_error")
        valid_times = all(t > timedelta(0) for t in times)
        if not all((valid_times, isfinite(self.io_timeout), self.io_timeout > 0)):
            raise Denied("internal_error")
        if self.session_idle > self.session_absolute:
            raise Denied("internal_error")

    def _validate_provenance(self) -> None:
        if not isinstance(self.version, str) or not self.version or self.benchmark != "BP-003":
            raise Denied("internal_error")
        development_version = self.version.startswith("development-")
        expected_approval = not development_version
        if self.development is not development_version or self.approved is not expected_approval:
            raise Denied("internal_error")

    def password_eligible(self, password: str) -> None:
        if not isinstance(password, str):
            raise Denied("password_policy_failed")
        if len(password) < self.min_password_length:
            raise Denied("password_policy_failed")
        if len(password.encode()) > self.max_password_bytes:
            raise Denied("password_policy_failed")


@dataclass(frozen=True)
class AuthorizationPolicy:
    version: str
    account_grants: Mapping[UUID, frozenset[str]]
    role_grants: Mapping[str, frozenset[str]]
    installation_actions: frozenset[str]
    authentication_actions: frozenset[str]

    def validate(self) -> None:
        if not self.version or not set(self.role_grants) <= ROLES:
            raise Denied("internal_error")
        grants = (
            *self.account_grants.values(),
            *self.role_grants.values(),
            self.installation_actions,
            self.authentication_actions,
        )
        if any(not g <= PUBLIC_ACTIONS for g in grants):
            raise Denied("internal_error")

    def allows(
        self,
        principal: Principal,
        action: str,
        project: UUID | None,
        membership: ProjectMembership | None,
    ) -> bool:
        if action not in PUBLIC_ACTIONS or principal.account.state != "active":
            return False
        if principal.credential.state != "active":
            return False
        grants = self.account_grants.get(principal.account.id, frozenset())
        if project is not None:
            if membership is None or membership.project_id != project:
                return False
            if membership.account_id != principal.account.id:
                return False
            grants = self.role_grants.get(membership.role, frozenset())
        token = principal.credential
        if isinstance(token, PersonalAccessToken) and not token_allows(token, action, project):
            return False
        return action in grants


def token_allows(token: PersonalAccessToken, action: str, project: UUID | None) -> bool:
    """The scope limits a PAT; one bound to a project acts only there, and an unbound one
    reaches a project only through a project action (EPIC-020, #179). The role decides."""
    if action not in token.scopes:
        return False
    if token.project_id is not None:
        return token.project_id == project
    return project is None or action in PROJECT_ACTIONS
