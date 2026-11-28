"""Run every product test suite, found by directory (Lote A of the audit, 2026-11-28).

    python tools/run_tests.py [--list] [ROOT ...]

A suite is one directory that holds `test_*.py` files; each runs in its own pytest
process, because the suites share module names (`conftest`, `test_http`, ...) and load
each other's fixtures by path. Nothing has to be listed by hand: a new test file is
picked up by the directory it lives in. Governance snapshots (`tests/fnd`, the delivery
approval suites, engineering_governance contracts) stay with `make technical-tests`.

The suites need the services of the CI: PostgreSQL (IDENTITY_TEST_DSN and friends) and,
for the Celery ones, RabbitMQ (FOUNDATION_BROKER_URL). Exit status 1 if any suite fails.
"""

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITES = (
    "src/backend",
    "tests/backend",
    "tests/job",
    "tests/security/contexts",
    "contracts/contexts/artifact_provenance",
    "contracts/contexts/identity_access",
    "contracts/contexts/job_orchestration",
    "contracts/contexts/operations_audit",
    "contracts/contexts/project_workspace",
)
NO_TESTS = 5
# Checks of historical baseline snapshots (catalogs and digests frozen before the #1047
# cut). They no longer match the living repository and leave with the archive (Lote B).
DESELECTED = {
    "tests/backend/identity_access/local_identity/test_slice_consolidation.py"
    "::test_story_0037_slice_consolidation": "story catalog of the SAR baseline",
    "contracts/contexts/identity_access/plt/contas-locais-bootstrap-unico-sessoes-tokens-e-adapter"
    "/test_auth_freeze.py::test_epic_008_politica": "openapi.yaml digest frozen at 2.6.0",
}


def suites(roots: list[str]) -> list[list[Path]]:
    found: dict[Path, list[Path]] = {}
    for root in roots:
        for path in sorted((ROOT / root).rglob("test_*.py")):
            if "__pycache__" not in path.parts and "node_modules" not in path.parts:
                found.setdefault(path.parent, []).append(path)
    return [files for _directory, files in sorted(found.items())]


def main(argv: list[str]) -> int:
    listing = "--list" in argv
    roots = [arg for arg in argv if arg != "--list"] or list(SUITES)
    failed = []
    for files in suites(roots):
        directory = files[0].parent.relative_to(ROOT)
        if listing:
            print(f"{directory} ({len(files)})")
            continue
        command = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        if any("from ." in file.read_text(encoding="utf-8") for file in files):
            command.append("--import-mode=importlib")  # the suite imports its conftest relatively
        for test in DESELECTED:
            if test.partition("::")[0] in {str(f.relative_to(ROOT)) for f in files}:
                command += ["--deselect", test]
        started = time.monotonic()
        result = subprocess.run([*command, *map(str, files)], cwd=ROOT, check=False)
        status = "ok" if result.returncode in (0, NO_TESTS) else "FAILED"
        print(f"== {status} {directory} ({time.monotonic() - started:.1f}s)", flush=True)
        if status != "ok":
            failed.append(str(directory))
    if failed:
        print("failed suites:\n  " + "\n  ".join(failed), file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
