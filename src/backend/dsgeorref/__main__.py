"""`python -m dsgeorref`: the operator CLI (EPIC-020, BC-016)."""

import sys

from dsgeorref.contexts.operator_experience.adapters.cli.main import main

sys.exit(main())
