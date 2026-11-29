"""Decide whether this run includes the scale tests (marker `scale`).

They run every night, on a manual dispatch and in the pull request that closes an epic:
the last lot of an epic says "Closes #N" (a GitHub closing keyword), so the epic is proved
at scale before it closes, with nothing to remember. Other pull requests skip them.
Writes args=<run_tests arguments> to $GITHUB_OUTPUT.
"""

from __future__ import annotations

import os
import re
import sys

CLOSING = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#\d+\b", re.IGNORECASE)
ALWAYS = {"schedule", "workflow_dispatch"}


def runs_scale(event: str, body: str | None) -> bool:
    if event in ALWAYS:
        return True
    return event == "pull_request" and bool(CLOSING.search(body or ""))


def main() -> int:
    scale = runs_scale(os.environ["GITHUB_EVENT_NAME"], os.environ.get("PR_BODY"))
    print(f"scale tests: {'yes' if scale else 'no'}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"args={'' if scale else '--no-scale'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
