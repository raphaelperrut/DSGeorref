"""What finished lots delivered, in `jobs.lot_results` and `jobs.lot_photos` (schema v21,
EPIC-037, ADR-089), and what each photo was made from, in `jobs.lot_origins` (schema v22, EPIC-049,
ADR-090)."""

from collections.abc import Sequence
from uuid import UUID

from dsgeorref.contexts.job_orchestration.application.lots.ports import Record
from psycopg.types.json import Jsonb

from .same import PostgresSame

KEPT = (
    *("lot_id", "fingerprint", "format", "georeferenced", "others"),
    *("sheets", "inom", "outline", "without_place"),
)


def _origins(facts: Record) -> list[tuple[str, ...]]:
    links = (facts.get("origin") or {}).get("links", [])
    told = ("step", "role", "name", "version", "sha256")
    return [(facts["name"], *(link[k] for k in told)) for link in links]


class PostgresKept(PostgresSame):
    def results(self, lots: Sequence[UUID]) -> dict[UUID, Record]:
        found = self._rows("SELECT * FROM jobs.lot_results WHERE lot_id = ANY(%s)", list(lots))
        return {row["lot_id"]: row for row in found}

    def kept_photos(self, lot_id: UUID) -> list[Record]:
        return self._rows(
            "SELECT facts, shape FROM jobs.lot_photos WHERE lot_id = %s ORDER BY place", lot_id
        )

    def keep(self, lot_id: UUID, result: Record, photos: Sequence[Record]) -> Record:
        """Takes the place of what was kept before, whole; the history of each photo grows."""
        self.forget(lot_id)
        self.add_results(lot_id, [photo["facts"] for photo in photos])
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
            cursor.executemany(
                "INSERT INTO jobs.lot_origins VALUES (%s, %s, %s, %s, %s, %s, %s)"
                " ON CONFLICT DO NOTHING",
                [(lot_id, *row) for photo in photos for row in _origins(photo["facts"])],
            )
        return made[0]

    def forget(self, lot_id: UUID) -> None:
        self.connection.execute("DELETE FROM jobs.lot_results WHERE lot_id = %s", (lot_id,))
