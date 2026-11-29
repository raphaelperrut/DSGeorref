"""Transport views of the BC-003 catalog (OpenAPI 2.6.0 shapes), shared by REST and CLI.

The HTTP adapter and the EPIC-020 CLI both render projects, roots and entries from here,
so a cursor printed by one surface is valid in the other.
"""

import base64
import binascii
from datetime import datetime
from typing import Any
from uuid import UUID

from dsgeorref.contexts.project_workspace.domain.catalog.model import CatalogError


def decode_cursor(value: str | None) -> tuple[datetime, UUID] | None:
    """The `page.nextCursor` of the project list, back to (created_at, id)."""
    if value is None:
        return None
    try:
        stamp, _, ident = (
            base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode().partition("|")
        )
        return datetime.fromisoformat(stamp), UUID(ident)
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise CatalogError("invalid_input") from error


def next_cursor(rows: list[dict[str, Any]], limit: int) -> str | None:
    if len(rows) < limit:
        return None
    last = rows[-1]
    raw = f"{last['created_at'].isoformat()}|{last['id']}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def root_view(row: dict[str, Any]) -> dict[str, Any]:
    """OpenAPI `WorkspaceRoot`."""
    return {
        "rootId": str(row["id"]),
        "name": row["name"],
        "readOnly": row["read_only"],
        "capabilities": list(row["capabilities"]),
    }


def entry_view(entry: Any, root_id: UUID) -> dict[str, Any]:
    """OpenAPI `WorkspaceEntry`."""
    return {
        "entryId": entry.entry_id,
        "rootId": str(root_id),
        "parentId": entry.parent_id,
        "name": entry.name,
        "kind": entry.kind,
        "sizeBytes": entry.size_bytes,
        "mediaType": None,
    }
