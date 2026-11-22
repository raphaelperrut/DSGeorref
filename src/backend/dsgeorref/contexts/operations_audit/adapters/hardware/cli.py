"""Hardware preflight for install time (STORY-0513).

    DSGEOREF_IDENTITY_DSN=... DSGEOREF_WORKSPACE_OBJECTS_DIR=... python -m \\
        dsgeorref.contexts.operations_audit.adapters.hardware.cli

Prints the report (resources and one decision per ExecutionProfile) as JSON and
records it. Exit 0: the CPU baseline fits; 3: it does not; 1: the preflight could
not run (configuration, database or profiles). Run the migrations first.
"""

import json
import os
import sys
from collections.abc import Mapping

from .runtime import build_preflight, directories_from

NOT_READY = 3


def main(environ: Mapping[str, str] | None = None) -> int:
    env = os.environ if environ is None else environ
    try:
        report = build_preflight(env["DSGEOREF_IDENTITY_DSN"], directories_from(env)).run()
    except Exception:
        # Fail closed without echoing connection details.
        print("hardware preflight: could not run", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ready"] else NOT_READY


if __name__ == "__main__":
    sys.exit(main())
