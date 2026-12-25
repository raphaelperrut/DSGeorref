"""The progress of a download on the terminal (EPIC-058 Lote 4, Owner's decision).

`Progress(label, stream)` is the callback of `fetch`: at most every `every_s` seconds,
and once at the end, it writes one line with the bytes so far, the share of the declared
size, the speed and the time left, such as
`BAND0: 1,23 GB de 2,36 GB (52%) · 3,4 MB/s · faltam ~6 min`. It goes to the error
stream, so a command whose report is redirected to a file still shows it.
"""

import time
from collections.abc import Callable
from typing import TextIO

GB, MB = 1e9, 1e6


def _amount(size: float) -> str:
    return (
        f"{size / GB:.2f} GB".replace(".", ",")
        if size >= GB
        else f"{size / MB:.1f} MB".replace(".", ",")
    )


def _left(seconds: float) -> str:
    if seconds < 90:
        return f"~{seconds:.0f} s"
    if seconds < 5400:
        return f"~{seconds / 60:.0f} min"
    return f"~{seconds / 3600:.1f} h".replace(".", ",")


class Progress:
    def __init__(
        self,
        label: str,
        stream: TextIO,
        every_s: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.label, self.stream, self.every_s, self.clock = label, stream, every_s, clock
        self.started = clock()
        self.shown = self.started
        self.before: int | None = None  # what was there at the first call

    def line(self, done: int, total: int | None) -> str:
        elapsed = max(self.clock() - self.started, 1e-6)
        speed = max(done - (self.before or 0), 0) / elapsed
        text = f"{self.label}: {_amount(done)}"
        if total:
            text += f" de {_amount(total)} ({100 * done / total:.0f}%)"
        text += f" · {_amount(speed)}/s"
        if total and speed > 0 and done < total:
            text += f" · faltam {_left((total - done) / speed)}"
        return text

    def __call__(self, done: int, total: int | None) -> None:
        now = self.clock()
        if self.before is None:
            self.before = done
        if now - self.shown < self.every_s and not (total and done >= total):
            return
        self.shown = now
        print(self.line(done, total), file=self.stream, flush=True)
