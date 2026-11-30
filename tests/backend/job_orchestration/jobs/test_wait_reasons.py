"""EPIC-069 Lote 1: one set of wait reasons in the code, the database and the contracts.

The API publishes the reasons as an extensible list (OpenAPI 2.13.0), so a new reason is not
a breaking change; this test keeps the list complete and in step with what the governor and
PostgreSQL can actually hold.
"""

import re

import psycopg
import yaml
from conftest import ROOT
from dsgeorref.contexts.job_orchestration.adapters.jobs import governed
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import resource_document
from dsgeorref.contexts.job_orchestration.domain.jobs.fairness import CONTENDING, WAIT_REASONS

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
SCHEMAS = OPENAPI["components"]["schemas"]
# Reasons that do not wait for room on the machine: nothing a returned reservation fixes.
NOT_WOKEN = {"capacity_unknown", "capacity_stale", "circuit_open"}


def published():
    """The three places the API shows a wait reason."""
    waiting = SCHEMAS["GovernorState"]["properties"]["waiting"]["items"]["properties"]
    queue = SCHEMAS["GovernorState"]["properties"]["queue"]["items"]["properties"]
    return {
        "JobItem.waitReason": SCHEMAS["JobItem"]["properties"]["waitReason"],
        "GovernorState.waiting.reason": waiting["reason"],
        "GovernorState.queue.waitReason": queue["waitReason"],
    }


def test_the_api_lists_every_reason_and_keeps_the_list_open():
    for where, schema in published().items():
        assert "enum" not in schema, where  # a closed enum would make a new reason breaking
        assert schema["x-extensible-enum"] == list(WAIT_REASONS), where
        assert "extensível" in schema["description"], where


def test_the_database_holds_exactly_these_reasons(jobs_db):
    with psycopg.connect(jobs_db) as connection:
        (definition,) = connection.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'work_units_wait_reason_check'"
        ).fetchone()
    assert set(re.findall(r"'([a-z_]+)'", definition)) == set(WAIT_REASONS)


def test_the_governor_wakes_every_reason_that_waits_for_room():
    woken = re.search(r"wait_reason IN \(([^)]*)\)", governed.DEFERRED).group(1)
    assert set(re.findall(r"'([a-z_]+)'", woken)) == set(WAIT_REASONS) - NOT_WOKEN
    assert set(CONTENDING) <= set(WAIT_REASONS)


def test_the_resource_profile_names_every_reason():
    deferral = resource_document()["admission"]["deferral"]
    assert all(reason in deferral for reason in WAIT_REASONS)
