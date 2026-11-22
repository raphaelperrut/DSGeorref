"""Stand-in for clamdscan in tests: exit 1 on the hostile marker, 0 otherwise."""

import sys
from pathlib import Path

MARKER = b"DSGEOREF-HOSTILE-TEST-MARKER"

if __name__ == "__main__":
    sys.exit(1 if MARKER in Path(sys.argv[1]).read_bytes() else 0)
