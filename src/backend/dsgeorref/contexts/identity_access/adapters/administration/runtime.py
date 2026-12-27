"""Compose STORY-0052 administration on the instance transactions and PostgreSQL UoW."""

import json
from importlib import import_module
from pathlib import Path
from typing import Any, cast

from dsgeorref.contexts.identity_access.adapters.local_identity.postgres import PostgresUnitOfWork
from dsgeorref.contexts.identity_access.application.local_identity.ports import Store
from dsgeorref.contexts.identity_access.application.local_identity.transactions import (
    IdentityTransactions,
)
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied, Record
from psycopg import sql

APPLICATION = "dsgeorref.contexts.identity_access.application.administration.controls"
POLICY = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/identity_access/plt"
    / "limites-idempotencia-audit-log-e-controles-administrat/policy.json"
)
SUPPORTED = "1.4.0"


def audit_query(store: Store, filters: Any, limit: int) -> list[Record]:
    """Keyset page over the append-only observations, oldest first; values are bound."""
    clauses, values = [sql.SQL("true")], cast(list[object], [])
    if filters.after is not None:
        clauses.append(sql.SQL("observed_at > %s"))
        values.append(filters.after)
    if filters.actor is not None:
        clauses.append(sql.SQL("actor_id = %s"))
        values.append(filters.actor)
    if filters.action is not None:
        clauses.append(sql.SQL("action = %s"))
        values.append(filters.action)
    if filters.position is not None:
        clauses.append(sql.SQL("(observed_at, id) > (%s, %s)"))
        values.extend(filters.position)
    query = sql.SQL(
        "SELECT id, actor_id, action, target_id, outcome, observed_at "
        "FROM identity.observations WHERE {} ORDER BY observed_at, id LIMIT %s"
    ).format(sql.SQL(" AND ").join(clauses))
    connection = getattr(store, "connection", None)
    if connection is None:
        raise Denied("internal_error")
    return list(connection.execute(query, [*values, limit]).fetchall())


def denial_counts(store: Store, window_seconds: int) -> list[Record]:
    """DENIED observations of the last window, aggregated; consumed by BC-014 detection.

    Only identifiers, codes and counts leave BC-002; the database clock decides the window.
    """
    if type(window_seconds) is not int or window_seconds < 1:
        raise Denied("internal_error")
    connection = getattr(store, "connection", None)
    if connection is None:
        raise Denied("internal_error")
    query = (
        "SELECT action, reason_code AS reason, target_id AS target, actor_id AS actor, "
        "count(*) AS denials FROM identity.observations WHERE outcome = 'DENIED' "
        "AND observed_at > clock_timestamp() - make_interval(secs => %s) "
        "GROUP BY action, reason_code, target_id, actor_id"
    )
    return list(connection.execute(query, [window_seconds]).fetchall())


def build_administration(
    tx: IdentityTransactions, policy_path: Path = POLICY
) -> tuple[IdentityTransactions, Any]:
    """Return transactions with administrator grants and the AdminControls service.

    The grant list comes from the published policy; an unknown version fails closed.
    """
    try:
        document = json.loads(policy_path.read_text(encoding="utf-8"))
        grants = document["authorization"]["instance_grants"]
        if document["version"] != SUPPORTED or grants["source"] != "administrator_account":
            raise ValueError("unsupported administration policy")
        if grants["project_scope"] is not False or grants["pat_requires_scope"] is not True:
            raise ValueError("unsupported grant scope")
        administration = frozenset(document["http"]["operations"].values())
        if document["own_account"]["credential"] != "browser_session":
            raise ValueError("unsupported own account credential")
        own = frozenset(document["own_account"]["operations"].values())
        module = import_module(APPLICATION)
        current = tx.access
        access = module.AdminAccess(
            current.uow,
            current.policy,
            current.profile,
            frozenset(getattr(current, "self_service", frozenset())) | own,
            administration,
        )
        administered = IdentityTransactions(
            access, tx.passwords, tx.web, tx.eligibility, tx._replay_key
        )
        return administered, module.AdminControls(administered, audit_query, document["version"])
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise Denied("internal_error") from error


def build_drain_reports(dsn: str, policy_path: Path = POLICY) -> Any:
    """BC-002 drain reads and transitions for the BC-010 worker runtime (REQ-WORKER-010)."""
    try:
        document = json.loads(policy_path.read_text(encoding="utf-8"))
        if document["version"] != SUPPORTED:
            raise ValueError("unsupported administration policy")
        return import_module(APPLICATION).DrainReports(PostgresUnitOfWork(dsn), SUPPORTED)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise Denied("internal_error") from error
