"""`dsgeorref ops`: the instance processes under the one executable (EPIC-020 decision 8).

Each command delegates to the entry point that already runs it, so nothing is duplicated:
the BC-010 supervision loop, worker, direct runner, readiness and reconcile, and the BC-014
hardware preflight. They read the instance configuration, need no token and keep the exit
codes of the command they start.
"""

from collections.abc import Mapping
from importlib import import_module
from typing import IO

from .language import Messages

JOBS = "dsgeorref.contexts.job_orchestration.adapters.messaging.commands"
HARDWARE = "dsgeorref.contexts.operations_audit.adapters.hardware.cli"
COMMANDS = ("supervise", "worker", "direct", "ready", "reconcile", "preflight")


def run(action: str, env: Mapping[str, str], err: IO[str], m: Messages) -> int:
    try:
        if action == "preflight":
            return int(import_module(HARDWARE).main(env))
        return int(import_module(JOBS).main([action], env))
    except KeyError:
        # A required variable is missing; never echo the configuration itself.
        print(m("error.configuration"), file=err)
        return 1
