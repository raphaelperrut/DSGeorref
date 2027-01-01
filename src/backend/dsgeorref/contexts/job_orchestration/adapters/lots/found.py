"""The history of the lots, searched and paged by the database (EPIC-037, ADR-089 D8), over what
is kept of each finished lot."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from dsgeorref.contexts.job_orchestration.application.lots.ports import Project, Record
from dsgeorref.contexts.job_orchestration.domain.lots.searching import Search

MATCHED = 3  # photos named in each lot
# `plain` and `sheet` of domain/lots/searching.py, on a column
PLAIN = (
    r"regexp_replace(lower(regexp_replace(normalize({}, NFKD), '[\u0300-\u036f]', '', 'g')),"
    r" '[^a-z0-9]+', ' ', 'g')"
)
SHEET = "regexp_replace(upper({}), '[^A-Z0-9]', '', 'g')"
NAMED = f"strpos({PLAIN.format('f.name')}, %(words)s) > 0"
SEEN = """
 FROM jobs.lots l
 JOIN unnest(%(ids)s::uuid[], %(names)s::text[], %(opens)s::boolean[]) AS p(id, name, opens)
   ON p.id = l.project_id
 WHERE l.state = 'succeeded' AND l.deleted_at IS NULL"""
ASKED = f"""
 AND (strpos({PLAIN.format("p.name || ' ' || l.name")}, %(words)s) > 0
  OR l.finished_at >= %(since)s AND l.finished_at < %(until)s
  OR EXISTS (SELECT FROM jobs.lot_results r WHERE r.lot_id = l.id
   AND (EXISTS (SELECT FROM unnest(r.sheets) AS s(mi) WHERE {SHEET.format("s.mi")} = %(sheet)s)
    OR EXISTS (SELECT FROM unnest(r.inom) AS s(inom)
     WHERE starts_with({SHEET.format("s.inom")}, %(inom)s))))
  OR p.opens AND EXISTS (SELECT FROM jobs.lot_photos f WHERE f.lot_id = l.id
   AND ({NAMED} OR starts_with(f.facts ->> 'date', %(date)s))))"""  # nosec B608 - only the constants above
PHOTOS = f""", ARRAY(SELECT f.name FROM jobs.lot_photos f
  WHERE p.opens AND f.lot_id = l.id AND {NAMED} ORDER BY f.place LIMIT {MATCHED}) AS matched"""  # nosec B608
AFTER = " AND (l.finished_at, l.id) < (%(finished)s, %(id)s)"
ORDER = " ORDER BY l.finished_at DESC, l.id DESC LIMIT %(limit)s"


def _given(projects: Sequence[Project], asked: Search | None) -> Record:
    given: Record = {
        "ids": [p.id for p in projects],
        "names": [p.name for p in projects],
        "opens": [p.opens for p in projects],
    }
    if asked is not None:
        when = asked.period
        given |= {
            "words": asked.words,
            "sheet": asked.sheet,
            "inom": asked.inom,
            "since": when and when.since,
            "until": when and when.until,
            "date": when and when.start,
        }
    return given


class PostgresFound:
    def __init__(self, connection: psycopg.Connection[Record]) -> None:
        self.connection = connection

    def _rows(self, query: str, *values: Any) -> list[Record]:
        return list(self.connection.execute(query, values).fetchall())

    def finished_projects(self) -> list[UUID]:
        found = self._rows(
            "SELECT DISTINCT project_id FROM jobs.lots"
            " WHERE state = 'succeeded' AND deleted_at IS NULL"
        )
        return [row["project_id"] for row in found]

    def existing(self) -> list[Record]:
        """Every lot that has a folder."""
        return self._rows(
            "SELECT * FROM jobs.lots WHERE deleted_at IS NULL AND output_path IS NOT NULL"
            " ORDER BY created_at, id"
        )

    def search(
        self,
        projects: Sequence[Project],
        asked: Search | None,
        after: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[Record]:
        """The last one that ended first; `matched`: the photos with the name that was asked."""
        given = _given(projects, asked) | {"limit": limit}
        if after is not None:
            given |= {"finished": after[0], "id": after[1]}
        matched = PHOTOS if asked else ", ARRAY[]::text[] AS matched"
        query = f"SELECT l.*{matched}{SEEN}{ASKED if asked else ''}"  # nosec B608
        query += (AFTER if after else "") + ORDER
        return list(self.connection.execute(query, given).fetchall())

    def count(self, projects: Sequence[Project], asked: Search | None) -> int:
        query = f"SELECT count(*) AS n{SEEN}{ASKED if asked else ''}"  # nosec B608
        found = self.connection.execute(query, _given(projects, asked)).fetchone()
        return int(found["n"]) if found else 0
