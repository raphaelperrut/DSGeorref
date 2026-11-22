"""Compose BC-010 job services on PostgreSQL; the plan authority fails closed by default."""

from dsgeorref.contexts.job_orchestration.application.jobs.service import (
    Jobs,
    PlanAuthority,
    unavailable_plans,
)
from psycopg.conninfo import conninfo_to_dict

from .postgres import PostgresJobsUnitOfWork


def build_jobs(dsn: str, plans: PlanAuthority = unavailable_plans) -> Jobs:
    if not conninfo_to_dict(dsn).get("dbname"):
        raise ValueError("database must be explicit")
    return Jobs(PostgresJobsUnitOfWork(dsn), plans)
