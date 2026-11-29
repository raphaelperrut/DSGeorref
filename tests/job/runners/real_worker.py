"""A real Celery worker over the shared core, with a test handler (EPIC-015 Lote 3).

Usage: real_worker.py DSN BROKER NAME LOG_DIR SLOW_SECONDS LEASE_SECONDS CONCURRENCY

The handler appends "<unit> <attempt>" to LOG_DIR/<NAME>.log when it starts, then
checkpoints for SLOW_SECONDS. A marker file LOG_DIR/<NAME>.ready appears once the
worker consumes. Maintenance tasks run when DSGEOREF_BACKUP_DIR and
DSGEOREF_WORKSPACE_OBJECTS_DIR are set, exactly as the production command does.
"""

import os
import sys
import time
from pathlib import Path

from celery.signals import worker_ready
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_worker
from dsgeorref.contexts.job_orchestration.adapters.messaging import commands
from dsgeorref.contexts.job_orchestration.adapters.messaging.celery_app import (
    build_celery,
    declare,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.maintenance import (
    register_maintenance,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.tasks import register
from dsgeorref.contexts.job_orchestration.adapters.messaging.topology import Topology

DSN, BROKER, NAME, LOG_DIR, SLOW, LEASE, CONCURRENCY = sys.argv[1:8]
LOG = Path(LOG_DIR) / f"{NAME}.log"


def handler(envelope, checkpoint):
    with LOG.open("a", encoding="utf-8") as log:
        log.write(f"{envelope['work_unit_id']} {envelope['attempt_id']}\n")
    deadline = time.monotonic() + float(SLOW)
    while time.monotonic() < deadline:
        checkpoint()
        time.sleep(0.2)


@worker_ready.connect
def announce(**_):
    (Path(LOG_DIR) / f"{NAME}.ready").touch()


if __name__ == "__main__":
    topology = Topology.load()
    app = build_celery(BROKER, topology)
    declare(app, topology)
    worker = build_worker(
        DSN, NAME, {"classic.match": handler}, commands.drain_reports(DSN), int(LEASE)
    )
    register(app, topology, worker)
    register_maintenance(app, topology, commands.maintenance(DSN, os.environ))
    app.worker_main(
        [
            "worker",
            "--pool=prefork",
            f"--concurrency={CONCURRENCY}",
            "-Q",
            ",".join(topology.queues.values()),
            "-n",
            f"{NAME}@%h",
            "--without-gossip",
            "--without-mingle",
            "--loglevel=WARNING",
        ]
    )
