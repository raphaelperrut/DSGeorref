"""Apply a person's review to the marginal metadata (EPIC-048 Lote 2, REQ-MTD-001): the
review (metadata-review 1.0.0) must name the version it reviews by the SHA-256 of its
file, and the result is a new version in a new file, never over an existing one, with
its publication request beside it (publishing.py: the reviewed version and the review
file in its lineage).
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from ...domain import marginal as mg
from .extracting import refuse_existing, write_new
from .publishing import metadata_request, request_path


def review(metadata: Path, change: Path, out: Path) -> dict[str, Any]:
    """The new version of `metadata` with the review `change`, written to `out`."""
    refuse_existing(out)
    parent_bytes = metadata.read_bytes()
    parent = json.loads(parent_bytes.decode("utf-8"))
    change_bytes = change.read_bytes()
    found = mg.parse_review(json.loads(change_bytes.decode("utf-8")))
    parent_sha = hashlib.sha256(parent_bytes).hexdigest()
    document = mg.apply_review(parent, parent_sha, found)
    sha = write_new(document, out)
    extra = (parent_sha, hashlib.sha256(change_bytes).hexdigest())
    write_new(metadata_request(document, out.name, "review", extra), request_path(out))
    return {"ok": True, "metadata": str(out), "sha256": sha, "document": document}
