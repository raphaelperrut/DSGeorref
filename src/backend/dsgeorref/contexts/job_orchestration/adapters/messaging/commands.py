"""Process entry points for BC-010 execution (EPIC-015 Lote 2, #190).

    python -m dsgeorref.contexts.job_orchestration.adapters.messaging.commands <command>

worker      Celery worker on the queues given by DSGEOREF_JOBS_QUEUES (default: all task
            queues); prefork, prefetch 1, late ack. SIGTERM is Celery's warm shutdown:
            the running unit finishes, unacknowledged messages return to the broker.
direct      Direct-mode runner loop on the same core; SIGTERM stops after the current unit.
supervise   Dispatcher, lease recovery, cancellation containment and drain
            reconciliation in one loop.
ready       Print readiness as JSON; exit 0 when ready, 1 otherwise.
reconcile   Check the cross-row job invariants in one read-only snapshot and print the
            report as JSON; exit 0 when every check passes, 1 otherwise. Needs only
            DSGEOREF_JOBS_DSN.

Configuration (all required unless noted): DSGEOREF_JOBS_DSN, DSGEOREF_BROKER_URL
(worker and supervise), DSGEOREF_JOBS_OWNER (optional, default host:pid). A worker that
also has DSGEOREF_BACKUP_DIR and DSGEOREF_WORKSPACE_OBJECTS_DIR (and optionally
DSGEOREF_PG_BIN) runs the BC-013 maintenance tasks; give it the maintenance queue.
"""

import json
import os
import signal
import socket
import sys
import time
from collections.abc import Callable, Mapping
from importlib import import_module
from typing import Any

from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_dispatcher,
    build_engine,
    build_invariants,
    build_reconciler,
    build_worker,
    resource_document,
)
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Handler
from dsgeorref.contexts.job_orchestration.application.jobs.worker import DrainAuthority, Worker
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

from .celery_app import build_celery, declare
from .maintenance import MaintenanceHandler, register_maintenance
from .publisher import CeleryPublisher
from .tasks import register
from .topology import Topology

IDENTITY_RUNTIME = "dsgeorref.contexts.identity_access.adapters.administration.runtime"
HARDWARE_RUNTIME = "dsgeorref.contexts.operations_audit.adapters.hardware.runtime"
PROVENANCE_RUNTIME = "dsgeorref.contexts.artifact_provenance.adapters.backup.runtime"


def handlers() -> Mapping[str, Handler]:
    """Task kinds known to this build. Processing kinds arrive with their epics; until
    then an unknown kind is poison and its unit goes to quarantine (fail closed)."""
    return {}


def maintenance(dsn: str, env: Mapping[str, str]) -> Mapping[str, MaintenanceHandler]:
    """BC-013 backup handlers when this worker has the backup and object directories."""
    backup_dir, objects_dir = (
        env.get("DSGEOREF_BACKUP_DIR"),
        env.get("DSGEOREF_WORKSPACE_OBJECTS_DIR"),
    )
    if not backup_dir or not objects_dir:
        return {}
    built: Mapping[str, MaintenanceHandler] = import_module(PROVENANCE_RUNTIME).build_maintenance(
        dsn, backup_dir, objects_dir, env.get("DSGEOREF_PG_BIN")
    )
    return built


def drain_reports(dsn: str) -> DrainAuthority:
    drain: DrainAuthority = import_module(IDENTITY_RUNTIME).build_drain_reports(dsn)
    return drain


class Stop:
    """Set by SIGTERM/SIGINT; loops finish the current step and exit."""

    def __init__(self) -> None:
        self.requested = False
        signal.signal(signal.SIGTERM, self.request)
        signal.signal(signal.SIGINT, self.request)

    def request(self, *_: Any) -> None:
        self.requested = True


def direct(worker: Worker, stop: Stop, idle_seconds: float = 1.0) -> None:
    while not stop.requested:
        if not worker.poll():
            time.sleep(idle_seconds)


def supervise(steps: Mapping[str, tuple[int, Callable[[], object]]], stop: Stop) -> None:
    """Run each step at its interval; a failing step is retried at the next tick."""
    due = dict.fromkeys(steps, 0.0)
    while not stop.requested:
        now = time.monotonic()
        for name, (interval, step) in steps.items():
            if now >= due[name]:
                due[name] = now + interval
                try:
                    step()
                except Exception as error:  # the loop must survive
                    print(f"supervise {name} failed: {type(error).__name__}", file=sys.stderr)
        time.sleep(0.2)


def reconcile(dsn: str) -> int:
    """Print the invariant report; any violation or an unreachable database exits 1."""
    try:
        report = build_invariants(dsn).run()
    except JobError as error:
        report = {"ok": False, "error": error.code}
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


def main(argv: list[str], env: Mapping[str, str] = os.environ) -> int:
    command = argv[0] if argv else ""
    dsn = env["DSGEOREF_JOBS_DSN"]
    if command == "reconcile":
        return reconcile(dsn)
    owner = env.get("DSGEOREF_JOBS_OWNER") or f"{socket.gethostname()}:{os.getpid()}"
    drain = drain_reports(dsn)
    worker = build_worker(dsn, owner, handlers(), drain)
    if command == "ready":
        state = worker.ready()
        print(json.dumps(state, sort_keys=True))
        return 0 if state["ready"] else 1
    if command == "direct":
        direct(worker, Stop())
        return 0
    topology = Topology.load()
    app = build_celery(env["DSGEOREF_BROKER_URL"], topology)
    if command == "supervise":
        declare(app, topology)
        engine, dispatcher = (
            build_engine(dsn, owner),
            build_dispatcher(dsn, CeleryPublisher(app, topology)),
        )
        reconciler, every = build_reconciler(dsn, drain), topology.intervals
        hardware = import_module(HARDWARE_RUNTIME)
        preflight = hardware.build_preflight(dsn, hardware.directories_from(env))
        refresh = resource_document()["capacity"]["snapshot_refresh_seconds"]
        supervise(
            {
                "dispatch": (every["dispatch"], dispatcher.run_once),
                "recover": (every["recover"], engine.recover),
                "contain": (every["contain"], engine.contain),
                "drain": (every["drain"], reconciler.reconcile),
                # EPIC-019: the Resource Governor reads capacity from this snapshot.
                "capacity": (refresh, preflight.run),
            },
            Stop(),
        )
        return 0
    if command == "worker":
        declare(app, topology)
        register(app, topology, worker)
        register_maintenance(app, topology, maintenance(dsn, env))
        queues = env.get("DSGEOREF_JOBS_QUEUES") or ",".join(topology.queues.values())
        app.worker_main(["worker", "--pool=prefork", "-Q", queues, "--loglevel=INFO"])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
