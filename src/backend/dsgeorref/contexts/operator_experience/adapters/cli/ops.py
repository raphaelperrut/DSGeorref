"""`dsgeorref ops`: the instance processes under the one executable (EPIC-020 decision 8).

Each command delegates to the entry point that already runs it, so nothing is duplicated:
the BC-010 supervision loop, worker, direct runner, readiness and reconcile, and the BC-014
hardware preflight. They read the instance configuration, need no token and keep the exit
codes of the command they start.

`ops replay FILE [--profile FILE] [--public-key FILE]` (EPIC-104 Lotes 3 and 4) checks the
bundle's SHA-256 (and, with --public-key, its Ed25519 signature, ADR-061), replays the
recorded scheduler decisions offline and prints the scheduler-replay/1 report: exit 0
when every decision is equivalent, 3 when any diverges or cannot be computed again, 1
when the file is unusable or does not verify.
It needs neither configuration nor database.
"""

import json
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import IO, Any

from .language import Messages

JOBS = "dsgeorref.contexts.job_orchestration.adapters.messaging.commands"
HARDWARE = "dsgeorref.contexts.operations_audit.adapters.hardware.cli"
REPLAY = "dsgeorref.contexts.job_orchestration.adapters.jobs.replaying"
COMMANDS = ("supervise", "worker", "direct", "ready", "reconcile", "preflight", "replay")


def run(
    action: str,
    env: Mapping[str, str],
    err: IO[str],
    m: Messages,
    args: Any = None,
    out: IO[str] | None = None,
) -> int:
    if action == "replay":
        return replay(args, out, err, m)
    try:
        if action == "preflight":
            return int(import_module(HARDWARE).main(env))
        return int(import_module(JOBS).main([action], env))
    except KeyError:
        # A required variable is missing; never echo the configuration itself.
        print(m("error.configuration"), file=err)
        return 1


def replay(args: Any, out: IO[str] | None, err: IO[str], m: Messages) -> int:
    module = import_module(REPLAY)
    profile = None if args.profile is None else Path(args.profile)
    public = None if args.public_key is None else Path(args.public_key)
    try:
        report, code = module.replay_file(Path(args.bundle), profile, public)
    except module.UnverifiedBundle:
        print(m("error.replay_signature"), file=err)
        return 1
    except ValueError:
        print(m("error.replay_input"), file=err)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
    return int(code)
