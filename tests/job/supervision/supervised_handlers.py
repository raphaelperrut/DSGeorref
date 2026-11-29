"""Stage handlers that run in the supervised child process (EPIC-067).

A spawned child re-imports a handler by its module name, so these live in a plain
module (imported as `supervised_handlers`) instead of the test module. Each handler that
the tests must watch writes its pid to $SUPERVISION_PIDFILE before blocking.
"""

import os
import signal
import subprocess
import time

from dsgeorref.contexts.job_orchestration.application.jobs.runner import TaskFailure

V1 = "1" * 64


def _pid(value=None):
    with open(os.environ["SUPERVISION_PIDFILE"], "a", encoding="utf-8") as handle:
        handle.write(f"{value or os.getpid()}\n")


def returns(envelope, context):
    gpu = context.placement["gpuDevice"]
    return f"artifacts://unit/{'cpu' if gpu is None else gpu}/{os.getpid()}"


def checkpoints(envelope, context):
    if context.restore(V1) is None:
        context.save(V1, "checkpoints://unit/step-1")
        raise TaskFailure("transient", "first_run_fails")
    return "artifacts://unit/resumed"


def bad_checkpoint(envelope, context):
    context.save("not-a-digest", "checkpoints://unit/x")
    return "artifacts://unit/never"


def cooperative(envelope, context):
    _pid()
    while True:
        context()  # a safe point: raises Cancelled once the job asked to stop
        time.sleep(0.1)


def stuck(envelope, context):
    _pid()
    time.sleep(600)  # stands for native code that never reaches a safe point


def stubborn(envelope, context):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    _pid()
    time.sleep(600)


def ignores_cancel(envelope, context):
    """Learns of the cancellation at a safe point and keeps going."""
    _pid()
    try:
        while True:
            context()
            time.sleep(0.1)
    except Exception:
        time.sleep(600)


def leaves_a_grandchild(envelope, context):
    child = subprocess.Popen(["sleep", "600"])
    _pid(child.pid)
    return "artifacts://unit/out"


def crashes(envelope, context):
    os._exit(3)


def unpicklable(envelope, context):
    return object()


def cleans_up_on_sigterm(envelope, context):
    """Gets the SIGTERM first and uses it to record that it could clean up."""

    def cleanup(_number, _frame):
        _pid("terminated")
        os._exit(0)

    signal.signal(signal.SIGTERM, cleanup)
    _pid()
    time.sleep(600)


def grandchild_ignores_sigterm(envelope, context):
    # SIG_IGN survives exec: only the group SIGKILL can stop this sleep.
    child = subprocess.Popen(["sh", "-c", "trap '' TERM; exec sleep 600"])
    time.sleep(0.2)  # let the trap be set before the stage ends
    _pid(child.pid)
    return "artifacts://unit/out"
