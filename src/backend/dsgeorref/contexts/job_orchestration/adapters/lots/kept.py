"""What finished lots delivered, in `jobs.lot_results` and `jobs.lot_photos` (schema v21,
EPIC-037, ADR-089)."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import psycopg
from dsgeorref.contexts.job_orchestration.application.lots.ports import Record
from psycopg.types.json import Jsonb

KEPT = (
    *("lot_id", "fingerprint", "format", "georeferenced", "others"),
    *("sheets", "inom", "outline", "without_place"),
)


class PostgresKept:
    def __init__(self, connection: psycopg.Connection[Record]) -> None:
        self.connection = connection

    def _rows(self, query: str, *values: Any) -> list[Record]:
        return list(self.connection.execute(query, values).fetchall())

    def results(self, lots: Sequence[UUID]) -> dict[UUID, Record]:
        found = self._rows("SELECT * FROM jobs.lot_results WHERE lot_id = ANY(%s)", list(lots))
        return {row["lot_id"]: row for row in found}

    def kept_photos(self, lot_id: UUID) -> list[Record]:
        return self._rows(
            "SELECT facts, shape FROM jobs.lot_photos WHERE lot_id = %s ORDER BY place", lot_id
        )

    def keep(self, lot_id: UUID, result: Record, photos: Sequence[Record]) -> Record:
        """Takes the place of what was kept before, whole."""
        self.forget(lot_id)
        given = {**result, "lot_id": lot_id, "outline": Jsonb(result["outline"])}
        made = self._rows(
            "INSERT INTO jobs.lot_results (lot_id, fingerprint, format, georeferenced, others,"
            " sheets, inom, outline, without_place) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " RETURNING *",
            *(given[k] for k in KEPT),
        )
        rows = []
        for place, photo in enumerate(photos):
            facts, shape = photo["facts"], photo["shape"]
            told = (lot_id, place, facts["name"], facts["state"], Jsonb(facts))
            rows.append((*told, None if shape is None else Jsonb(shape)))
        with self.connection.cursor() as cursor:
            cursor.executemany("INSERT INTO jobs.lot_photos VALUES (%s, %s, %s, %s, %s, %s)", rows)
        return made[0]

    def forget(self, lot_id: UUID) -> None:
        self.connection.execute("DELETE FROM jobs.lot_results WHERE lot_id = %s", (lot_id,))
