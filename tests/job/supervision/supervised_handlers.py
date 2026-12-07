"""Stage handlers that run in the supervised child process (EPIC-067).

A spawned child re-imports a handler by its module name, so these live in a plain
module (imported as `supervised_handlers`) instead of the test module. Each handler that
the tests must watch writes its pid to $SUPERVISION_PIDFILE before blocking.
"""

import hashlib
import os
import signal
import subprocess
import time

from dsgeorref.contexts.job_orchestration.application.jobs.runner import TaskFailure

MANIFEST = {"format": "unit-state/1", "codeVersion": "1.0.0", "inputs": {}, "schemas": {}}


def content(ref):
    """The content digest of a fake checkpoint: its content is the ref text itself."""
    return hashlib.sha256(ref.encode()).hexdigest()


def _pid(value=None):
    with open(os.environ["SUPERVISION_PIDFILE"], "a", encoding="utf-8") as handle:
        handle.write(f"{value or os.getpid()}\n")


def returns(envelope, context):
    gpu = context.placement["gpuDevice"]
    return f"artifacts://unit/{'cpu' if gpu is None else gpu}/{os.getpid()}"


def checkpoints(envelope, context):
    if context.restore(MANIFEST) is None:
        context.save(MANIFEST, "checkpoints://unit/step-1", content("checkpoints://unit/step-1"))
        raise TaskFailure("transient", "handler_crashed")
    return "artifacts://unit/resumed"


def bad_checkpoint(envelope, context):
    context.save({"format": "unit-state/1"}, "checkpoints://unit/x", content("x"))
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


def _escape():
    # start_new_session: the grandchild leaves the stage's process group (setsid).
    child = subprocess.Popen(["sleep", "600"], start_new_session=True)
    _pid(child.pid)


def escapes_and_returns(envelope, context):
    _escape()
    return "artifacts://unit/out"


def escapes_and_hangs(envelope, context):
    _escape()
    time.sleep(600)


def hogs_memory(envelope, context):
    _pid()
    data = b"x" * (400 * 1024 * 1024)  # written, so resident: above an interactive reserve
    time.sleep(600)
    return str(len(data))


def daemonizes_and_returns(envelope, context):
    """A daemon by double fork: its parent (sh) exits at once, so the sleep is orphaned
    and, out of the group too, is found only because the stage's child is a subreaper."""
    shell = subprocess.run(
        ["sh", "-c", "setsid sleep 600 >/dev/null 2>&1 & echo $!"],
        capture_output=True,
        text=True,
        check=True,
    )
    _pid(int(shell.stdout.strip()))
    time.sleep(1.5)  # a memory sample sees the orphan in the tree
    return "artifacts://unit/out"


def brief(envelope, context):
    """A short stage with safe points, as the storm runs it hundreds of times."""
    for _ in range(3):
        context()
        time.sleep(0.05)
    return "artifacts://unit/out"
