"""A real Celery worker over the shared core, with fault-injecting handlers (EPIC-016 Lote 3).

Usage: resilience_worker.py DSN BROKER NAME LOG_DIR LEASE_SECONDS CONCURRENCY

Every handler appends "<unit> <attempt> <kind> <note>" to LOG_DIR/<NAME>.log when it
starts, so a test can count how often a unit really ran. The kind of the work unit picks
the behaviour:

test.ok          returns artifacts://<unit>
test.stuck       never reaches a safe point for STUCK_SECONDS, then tries to publish
test.flaky       crashes on the first run of the unit, succeeds afterwards
test.permanent   fails permanently on the first run of the unit, succeeds afterwards
test.invalid     returns an absolute host path as its result
test.checkpoint  first run: saves a checkpoint and kills its own process; next run:
                 restores it (logged as the note) and succeeds
test.upgraded    EPIC-066: first run saves with code 1.0.0 and dies; next run declares
                 code 2.0.0, finds nothing compatible and starts from scratch
test.tampered    EPIC-066: first run saves a checkpoint whose content is not what it
                 declares and dies; next run cannot verify it and starts from scratch
test.staged      EPIC-066: saves one checkpoint per step (each supersedes the last) and
                 succeeds; the first run of every fourth unit fails transiently after
                 step 2, and the retry resumes from that step

A marker file LOG_DIR/<NAME>.ready appears once the worker consumes.
"""

import hashlib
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
from dsgeorref.contexts.job_orchestration.adapters.messaging.tasks import register
from dsgeorref.contexts.job_orchestration.adapters.messaging.topology import Topology
from dsgeorref.contexts.job_orchestration.application.jobs.runner import TaskFailure

DSN, BROKER, NAME, LOG_DIR, LEASE, CONCURRENCY = sys.argv[1:7]
LOGS = Path(LOG_DIR)
STUCK_SECONDS = 5
MANIFEST = {"format": "unit-state/1", "codeVersion": "1.0.0", "inputs": {}, "schemas": {}}


def content(ref):
    """The content digest of a fake checkpoint: its content is the ref text itself."""
    return hashlib.sha256(ref.encode()).hexdigest()


def started(envelope, note=""):
    unit = envelope["work_unit_id"]
    with (LOGS / f"{NAME}.log").open("a", encoding="utf-8") as log:
        log.write(f"{unit} {envelope['attempt_id']} {envelope['kind']} {note or '-'}\n")
        log.flush()
        os.fsync(log.fileno())
    runs = sum(
        line.startswith(unit)
        for path in LOGS.glob("*.log")
        for line in path.read_text().splitlines()
    )
    return unit, runs


def ok(envelope, context):
    unit, _runs = started(envelope)
    context()
    return f"artifacts://{unit}"


def stuck(envelope, context):
    started(envelope)
    time.sleep(STUCK_SECONDS)  # ignores cancellation: no safe point
    return "artifacts://late"


def flaky(envelope, context):
    unit, runs = started(envelope)
    if runs == 1:
        raise RuntimeError("transient fault injected")
    return f"artifacts://{unit}"


def permanent(envelope, context):
    unit, runs = started(envelope)
    if runs == 1:
        raise TaskFailure("permanent", "bad_input")
    return f"artifacts://{unit}"


def invalid(envelope, context):
    started(envelope)
    return "/var/lib/dsgeorref/out.tif"


def checkpoint(envelope, context):
    restored = context.restore(MANIFEST)
    unit, _runs = started(envelope, restored or "")
    if restored is None:
        ref = f"checkpoints://{unit}/half"
        context.save(MANIFEST, ref, content(ref))
        os._exit(1)  # the pool child dies after the checkpoint commit
    return f"artifacts://{unit}"


def _resumed(envelope, context, manifest, content_of):
    """Restore and log what came back; the first run saves and dies after the commit."""
    restored = context.restore(manifest)
    unit, runs = started(envelope, restored or "")
    if runs == 1:
        ref = f"checkpoints://{unit}/half"
        context.save(manifest, ref, content_of(ref))
        os._exit(1)
    return f"artifacts://{unit}"


def ran_before(envelope):
    unit = envelope["work_unit_id"]
    return any(
        line.startswith(unit)
        for path in LOGS.glob("*.log")
        for line in path.read_text().splitlines()
    )


def upgraded(envelope, context):
    manifest = {**MANIFEST, "codeVersion": "2.0.0"} if ran_before(envelope) else MANIFEST
    return _resumed(envelope, context, manifest, content)


def tampered(envelope, context):
    return _resumed(envelope, context, MANIFEST, lambda ref: content(ref + "/other"))


def staged(envelope, context):
    restored = context.restore(MANIFEST)
    unit, runs = started(envelope, restored or "")
    first = 0 if restored is None else int(restored.rsplit("/", 1)[1]) + 1
    for step in range(first, 3):
        context()  # a safe point between steps
        ref = f"checkpoints://{unit}/{step}"
        context.save(MANIFEST, ref, content(ref))
        if step == 1 and runs == 1 and int(unit[-1], 16) % 4 == 0:
            raise RuntimeError("transient failure after step 1")
    return f"artifacts://{unit}"


HANDLERS = {
    "test.ok": ok,
    "test.stuck": stuck,
    "test.flaky": flaky,
    "test.permanent": permanent,
    "test.invalid": invalid,
    "test.checkpoint": checkpoint,
    "test.upgraded": upgraded,
    "test.tampered": tampered,
    "test.staged": staged,
}


@worker_ready.connect
def announce(**_):
    (LOGS / f"{NAME}.ready").touch()


if __name__ == "__main__":
    topology = Topology.load()
    app = build_celery(BROKER, topology)
    declare(app, topology)
    worker = build_worker(
        DSN, NAME, HANDLERS, commands.drain_reports(DSN), int(LEASE), verifier=content
    )
    register(app, topology, worker)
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
