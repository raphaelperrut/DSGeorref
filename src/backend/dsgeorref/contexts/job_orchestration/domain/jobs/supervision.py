"""Stage supervision profile (EPIC-067): which kinds run in a supervised child process.

The worker heartbeats a supervised stage every `heartbeat_seconds` and measures its
process tree every `memory_sample_seconds`.

A kind declared with mode `process` gets a wall clock and a grace between SIGTERM and
SIGKILL; every other kind runs in the worker process and stops only at its safe points.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from .model import JobError

MODES = frozenset({"in_process", "process"})
ENTRY_KEYS = frozenset({"mode", "wall_clock_seconds", "grace_seconds"})


@dataclass(frozen=True)
class StageLimits:
    wall_clock_seconds: int
    grace_seconds: int


@dataclass(frozen=True)
class SupervisionProfile:
    heartbeat_seconds: int
    memory_sample_seconds: int
    kinds: Mapping[str, StageLimits]

    def limits(self, kind: str) -> StageLimits | None:
        """The limits of a supervised kind, or None when it runs in the worker process."""
        return self.kinds.get(kind)

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "SupervisionProfile":
        try:
            heartbeat = _positive(document["heartbeat_seconds"])
            sample = _positive(document["memory_sample_seconds"])
            defaults = document["process_defaults"]
            kinds = {
                kind: limits
                for kind, entry in document["kinds"].items()
                if (limits := _entry(kind, entry, defaults)) is not None
            }
        except (KeyError, TypeError, AttributeError) as error:
            raise JobError("invalid_input") from error
        return cls(heartbeat, sample, MappingProxyType(kinds))


def _entry(kind: Any, entry: Any, defaults: Mapping[str, Any]) -> StageLimits | None:
    if not isinstance(kind, str) or not kind or not isinstance(entry, Mapping):
        raise JobError("invalid_input")
    if set(entry) - ENTRY_KEYS or entry.get("mode") not in MODES:
        raise JobError("invalid_input")
    if entry["mode"] == "in_process":
        if set(entry) != {"mode"}:
            raise JobError("invalid_input")  # limits on an unsupervised kind would be ignored
        return None
    return StageLimits(
        _positive(entry.get("wall_clock_seconds", defaults["wall_clock_seconds"])),
        _positive(entry.get("grace_seconds", defaults["grace_seconds"])),
    )


def _positive(value: Any) -> int:
    if type(value) is not int or value < 1:
        raise JobError("invalid_input")
    return value
