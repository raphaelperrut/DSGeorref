"""The same photograph in the lots of a project, in `jobs.photo_results` and `jobs.photo_choices`
(schema v23, EPIC-070, ADR-092). Which photograph a GeoTIFF came from is in `jobs.lot_origins`."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.application.lots.ports import Record
from psycopg.types.json import Jsonb

from .found import PostgresFound

MEASURES = (
    *("error_m", "error_most_m", "orthophoto", "pixel_m", "inliers", "points", "relief_m"),
    *("neighbours_m", "reference", "matcher", "provider", "acquired", "ground"),
)
SAME = ("error_m", "error_most_m", "ground")
RESULTS = """
SELECT o.sha256 AS photograph_sha256, p.lot_id, p.name AS photo, p.state, p.facts,
 l.name AS lot_name, l.finished_at, r.decision
FROM jobs.lot_origins o
JOIN jobs.lot_photos p ON p.lot_id = o.lot_id AND p.name = o.photo
JOIN jobs.lots l ON l.id = p.lot_id
LEFT JOIN LATERAL (
 SELECT decision FROM jobs.lot_reviews v
 WHERE v.lot_id = p.lot_id AND v.photo = p.name ORDER BY number DESC LIMIT 1
) r ON true
WHERE o.step = 'render' AND o.role = 'target' AND p.state <> 'none'
 AND l.project_id = %s AND l.state = 'succeeded' AND l.deleted_at IS NULL
"""
ORDER = " ORDER BY photograph_sha256, l.finished_at, p.lot_id, p.name"


def _made(row: Record | None) -> tuple[Any, ...] | None:
    """What makes a result another one. How far it is from the photos beside it is not: that
    changes when one of them is refused."""
    if row is None:
        return None
    told = (row["photograph_sha256"], row["file_sha256"], row["state"])
    return (*told, *(row["facts"][n] for n in SAME))


def _photograph(facts: Record) -> str | None:
    links = (facts.get("origin") or {}).get("links", [])
    wanted = (k["sha256"] for k in links if (k["step"], k["role"]) == ("render", "target"))
    return next(wanted, None)


class PostgresSame(PostgresFound):
    def add_results(self, lot_id: UUID, photos: Sequence[Record]) -> None:
        """What is new or came out another way is one more line; the ones before stay."""
        query = (
            "SELECT DISTINCT ON (photo) * FROM jobs.photo_results WHERE lot_id = %s"
            " ORDER BY photo, number DESC"
        )
        last = {row["photo"]: row for row in self._rows(query, lot_id)}
        new: list[tuple[Any, ...]] = []
        for facts in photos:
            sha256 = _photograph(facts)
            if sha256 is None or facts["state"] == "none":
                continue
            measured = {name: facts.get(name) for name in MEASURES}
            told = (sha256, facts.get("file_sha256"), facts["state"], measured)
            if _made(last.get(facts["name"])) != (*told[:3], *(measured[n] for n in SAME)):
                new.append((lot_id, facts["name"], *told[:3], Jsonb(measured)))
        with self.connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO jobs.photo_results"
                " (lot_id, photo, photograph_sha256, file_sha256, state, facts)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                new,
            )

    def drop_results(self, lot_id: UUID) -> None:
        """Only of a lot that was deleted; the table refuses any other."""
        self.connection.execute("DELETE FROM jobs.photo_results WHERE lot_id = %s", (lot_id,))

    def photograph(self, lot_id: UUID, photo: str) -> str | None:
        found = self._rows(
            "SELECT o.sha256 FROM jobs.lot_origins o JOIN jobs.lot_photos p"
            " ON p.lot_id = o.lot_id AND p.name = o.photo WHERE o.lot_id = %s AND o.photo = %s"
            " AND o.step = 'render' AND o.role = 'target' AND p.state <> 'none'",
            *(lot_id, photo),
        )
        return str(found[0]["sha256"]) if found else None

    def sharing(self, project: UUID, lot_id: UUID) -> list[Record]:
        """Every result of the photographs of a lot that have more than one."""
        mine = (
            " AND o.sha256 IN (SELECT m.sha256 FROM jobs.lot_origins m WHERE m.lot_id = %s"
            " AND m.step = 'render' AND m.role = 'target')"
        )
        rows = self._rows(RESULTS + mine + ORDER, project, lot_id)
        many: dict[str, int] = {}
        for row in rows:
            many[row["photograph_sha256"]] = many.get(row["photograph_sha256"], 0) + 1
        return [row for row in rows if many[row["photograph_sha256"]] > 1]

    def same(self, project: UUID, sha256: str) -> list[Record]:
        return self._rows(RESULTS + " AND o.sha256 = %s" + ORDER, project, sha256)

    def choices(self, project: UUID, sha256: str | None = None) -> list[Record]:
        """The choices of people: of one photograph, all of them; of the project, the last of
        each photograph."""
        if sha256 is not None:
            return self._rows(
                "SELECT * FROM jobs.photo_choices WHERE project_id = %s"
                " AND photograph_sha256 = %s ORDER BY number",
                *(project, sha256),
            )
        return self._rows(
            "SELECT DISTINCT ON (photograph_sha256) * FROM jobs.photo_choices"
            " WHERE project_id = %s ORDER BY photograph_sha256, number DESC",
            project,
        )

    def choose(self, choice: Record) -> None:
        self.connection.execute(
            "INSERT INTO jobs.photo_choices"
            " (project_id, photograph_sha256, lot_id, photo, chosen, decided_by, person) VALUES"
            " (%(project_id)s, %(photograph_sha256)s, %(lot_id)s, %(photo)s, %(chosen)s,"
            " %(decided_by)s, %(person)s)",
            choice,
        )

    def one_at_a_time(self, project: UUID, sha256: str) -> None:
        """Two people choosing for the same photograph: the second sees what the first did."""
        self.connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{project}{sha256}",)
        )

    def _each(self, query: str, keys: Sequence[tuple[UUID, str]]) -> list[Record]:
        lots, photos = [k[0] for k in keys], [k[1] for k in keys]
        joined = " JOIN unnest(%s::uuid[], %s::text[]) AS k(lot, name)"
        return self._rows(query + joined + " ON lot_id = k.lot AND photo = k.name", lots, photos)

    def made(self, keys: Sequence[tuple[UUID, str]]) -> list[Record]:
        return self._each("SELECT r.* FROM jobs.photo_results r", keys)

    def decided(self, keys: Sequence[tuple[UUID, str]]) -> list[Record]:
        """Every decision of the review, and not only the last ones."""
        return self._each("SELECT v.* FROM jobs.lot_reviews v", keys)
