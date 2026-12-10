"""The ModelRunner contract of an AI matcher (EPIC-050 Lote 2, ADR-052, REQ-AI-005).

A runner declares what it takes and gives, its precision, its device, how deterministic
it is and its budget, before anything runs. The DISK + LightGlue runner (adapters/onnx):

- input: two grayscale working images (uint8), each with its mask (terrain of the photo,
  valid area of the reference); output: matched points of both, in working pixels;
- precision float32, device CPU, determinism of the pack (BOUNDED_NONDETERMINISTIC for
  DISK + LightGlue: the same files and threads give the same matches on the same
  machine, which the probe checks; other machines may differ in the last bits);
- budget: at most `max_keypoints` keypoints per image (the strongest, inside the mask)
  and `threads` CPU threads.

Nothing here imports a runtime or opens a model.
"""

import re
from dataclasses import dataclass

from .fields import RecoveryError

VERSION = re.compile(r"^([0-9]+)\.([0-9]+)\.([0-9]+)")
DEVICE = "CPU"
PRECISION = "float32"
MAX_KEYPOINTS = 16384
MAX_THREADS = 64


@dataclass(frozen=True)
class RunnerSettings:
    max_keypoints: int = 4096  # as in the spike #1127 and the December experiments
    threads: int = 1  # one thread: the same matches run after run (the probe checks it)

    def __post_init__(self) -> None:
        if not 64 <= self.max_keypoints <= MAX_KEYPOINTS:
            raise RecoveryError(f"max_keypoints deve ficar entre 64 e {MAX_KEYPOINTS}")
        if not 1 <= self.threads <= MAX_THREADS:
            raise RecoveryError(f"threads deve ficar entre 1 e {MAX_THREADS}")


def runtime_satisfies(found: str, minimum: str) -> bool:
    """Is the installed runtime version (`1.32.0`, maybe with a suffix) >= the minimum?"""
    head = VERSION.match(found)
    if head is None:
        return False
    wanted = tuple(int(p) for p in minimum.split("."))
    return tuple(int(p) for p in head.groups()) >= wanted
