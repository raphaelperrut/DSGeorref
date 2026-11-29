"""Following a job from the CLI (EPIC-020 Lote 2): `jobs events --follow` and `jobs wait`.

Both read the same persisted source as the REST polling and SSE (never the broker), at
the poll interval of the rest-sse contract. `follow` prints each event once, in order,
until the job ends; `wait` reports progress on stderr and leaves with the code of the
final state, so scripts can branch on it.
"""

import json
import time
from collections.abc import Callable
from typing import IO, Any

from dsgeorref.contexts.job_orchestration.application.jobs.views import event_view, job_view
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JOB_TERMINAL

from .language import Messages
from .session import JOBS, Session

# Exit codes of `jobs wait` by final state (cli.json); 13 when --timeout is reached.
FINAL = {"succeeded": 0, "partial": 10, "failed": 11, "cancelled": 12}
TIMEOUT = 13


class Clock:
    """Monotonic time and sleep, replaceable in tests."""

    def __init__(
        self,
        now: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.now, self.sleep = now, sleep


def _event_line(event: dict[str, Any], as_json: bool) -> str:
    if as_json:
        return json.dumps(event, ensure_ascii=False)
    return f"{event['sequence']}\t{event['type']}\t{event['occurredAt']}"  # all server-made


def follow(session: Session, args: Any, out: IO[str], as_json: bool, clock: Clock) -> int:
    """Print the events after --after until the job is terminal and nothing is left."""
    jobs = session.context(JOBS)
    source = jobs.surface.follow(session.credential, args.job_id)
    after, deadline = args.after, _deadline(args, clock)
    while True:
        state, rows = source(after)
        for row in rows:
            print(_event_line(event_view(row), as_json), file=out, flush=True)
            after = row["sequence"]
        if state in JOB_TERMINAL and not rows:
            return 0
        if deadline is not None and clock.now() >= deadline:
            return TIMEOUT
        if not rows:
            clock.sleep(jobs.profile.poll_interval)


def wait(
    session: Session,
    args: Any,
    out: IO[str],
    err: IO[str],
    as_json: bool,
    m: Messages,
    clock: Clock,
) -> int:
    """Poll the job until it ends; progress goes to stderr, the final job to stdout."""
    jobs = session.context(JOBS)
    deadline, seen = _deadline(args, clock), None
    while True:
        job = job_view(jobs.surface.get(session.credential, args.job_id))
        shown = (job["state"], job["progress"])
        if not as_json and shown != seen:
            print(
                m("info.progress", state=job["state"], percent=round(100 * job["progress"])),
                file=err,
            )
        seen = shown
        if job["state"] in JOB_TERMINAL:
            document = {"data": job}
            print(json.dumps(document, ensure_ascii=False) if as_json else job["state"], file=out)
            return FINAL[job["state"]]
        if deadline is not None and clock.now() >= deadline:
            print(m("info.timeout", seconds=args.timeout), file=err)
            return TIMEOUT
        clock.sleep(jobs.profile.poll_interval)


def _deadline(args: Any, clock: Clock) -> float | None:
    timeout = getattr(args, "timeout", None)
    return None if timeout is None else clock.now() + timeout
