"""Apply a person's review to the marginal metadata (EPIC-048 Lote 2, REQ-MTD-001): the
review (metadata-review 1.0.0) must name the version it reviews by the SHA-256 of its
file, and the result is a new version in a new file, never over an existing one.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from ...domain import marginal as mg
from .extracting import write_new


def review(metadata: Path, change: Path, out: Path) -> dict[str, Any]:
    """The new version of `metadata` with the review `change`, written to `out`."""
    if out.exists():
        raise mg.ReviewRefused(f"{out.name} já existe: uma versão nunca é sobrescrita")
    parent_bytes = metadata.read_bytes()
    parent = json.loads(parent_bytes.decode("utf-8"))
    found = mg.parse_review(json.loads(change.read_text(encoding="utf-8")))
    document = mg.apply_review(parent, hashlib.sha256(parent_bytes).hexdigest(), found)
    sha = write_new(document, out)
    return {"ok": True, "metadata": str(out), "sha256": sha, "document": document}
