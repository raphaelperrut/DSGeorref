"""The files of the lots a person marked, taken together (EPIC-070 Lote 2, ADR-092 D5).

Either every file, each lot in its own folder, or one GeoTIFF of each photograph: the best of the
ones the marked lots have. Nothing is made, moved nor deleted on the server: this is only a list
of files that are already there, and a table that says from which lot each photo came.
"""

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.artifact_provenance.domain.formats import REFUSED as UNREADABLE
from dsgeorref.contexts.job_orchestration.domain.lots import current
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

from .keeping import LotKeeper
from .ports import LotAuthorizer, LotUnitOfWork, Record
from .results import reviewed

TABLE, LICENCES, OF_LICENCES = "fotos.csv", "LICENCAS.txt", "licencas"
POINTS, OUT = "pontos", "recusadas"
GEOREF = "_georref"
FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass(frozen=True)
class File:
    lot_id: UUID | None  # None: written for this
    name: str
    target: str
    content: Path | bytes

    @property
    def size(self) -> int:
        made = self.content
        return len(made) if isinstance(made, bytes) else made.stat().st_size


@dataclass(frozen=True)
class Gathered:
    photos: int
    repeated: int
    files: list[File]


class GatheredDelivery(Protocol):
    def folder(self, output: str | None) -> Path | None: ...
    def standing(self, output: str | None, *, whole: bool = True) -> str | None: ...
    def files(self, output: str | None) -> list[tuple[str, int]] | None: ...


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def by_photo(files: Iterable[str], photos: Iterable[str]) -> dict[str, list[str]]:
    """Of each photo, its files: by its name in the GeoTIFFs and the reports, and in the points
    by the pair, which begins with it written another way. The longest name that fits is it:
    `foto-1-2` is not of `foto-1`."""
    found: dict[str, list[str]] = {name: [] for name in photos}
    pairs = sorted(((_slug(name), name) for name in found), key=lambda p: -len(p[0]))
    for file in files:
        top, last = file.partition("/")[0], PurePosixPath(file).name
        if top == OUT:
            continue
        if top == POINTS:
            owner = next((n for slug, n in pairs if last.startswith(f"{slug}-")), None)
        else:
            owner = last.rpartition(GEOREF)[0] or None
        if owner in found:
            found[owner].append(file)
    return found


def _folders(rows: Sequence[Record]) -> dict[UUID, str]:
    """A folder for each lot, with a name that Windows takes and no other lot has."""
    found: dict[UUID, str] = {}
    used: set[str] = set()
    for row in rows:
        plain = FORBIDDEN.sub("_", f"{row['project'].name} {row['lot']['name']}").rstrip(". ")
        name, k = plain, 2
        while name.casefold() in used:
            name, k = f"{plain} ({k})", k + 1
        used.add(name.casefold())
        found[row["lot"]["id"]] = name
    return found


def _copies(row: Record, mine: Iterable[str], folder: str, used: set[str]) -> Iterator[File]:
    """The files of these photos. `used`: the names already taken by the lots before; another
    photograph with one of them goes inside a folder with the name of its lot."""
    owned = by_photo(row["files"], [p["name"] for p in row["photos"]])
    for photo in mine:
        again = photo.casefold() in used
        used.add(photo.casefold())
        for name in owned[photo]:
            top, _, rest = name.partition("/")
            target = f"{top}/{folder}/{rest}" if again else name
            yield File(row["lot"]["id"], name, target, Path(row["path"]) / name)


@dataclass(frozen=True)
class LotGathering:
    uow: LotUnitOfWork
    access: LotAuthorizer
    names: Callable[[Sequence[UUID]], Mapping[UUID, str]]
    delivery: GatheredDelivery
    keeper: LotKeeper
    table: Callable[[Iterable[Record]], Iterator[bytes]]
    same_within_m: float

    def _lots(self, credential: Any, wanted: Sequence[UUID]) -> list[Record]:
        """All of them or none: who marked three lots does not take two without knowing it."""
        self.access.authenticate(credential)
        with self.uow() as store:
            lots = [lot for i in dict.fromkeys(wanted) if (lot := store.get(i)) is not None]
        if len(lots) != len(set(wanted)) or not lots:
            raise LotError("lot_not_found")
        for project in {lot["project_id"] for lot in lots}:
            self.access.authorize(credential, "lot:read", project, mutation=False)
        for lot in lots:
            opens = self.delivery.standing(lot["output_path"], whole=False)
            if lot["state"] != "succeeded" or opens in (None, UNREADABLE):
                raise LotError("lot_not_found")
        return sorted(lots, key=lambda lot: (lot["finished_at"], str(lot["id"])))

    def _row(self, lot: Record, kept: Record, name: str) -> Record:
        with self.uow() as store:
            rows = store.kept_photos(lot["id"])
            decided = {r["photo"]: r for r in store.reviews(lot["id"])}
        photos = reviewed([r["facts"] for r in rows], decided)
        told = [
            p | {"shape": r["shape"], "standing": current.standing(r["facts"]["state"], (
                decided.get(p["name"]) or {}).get("decision"))}
            for p, r in zip(photos, rows, strict=True)
        ]  # fmt: skip
        where = Path(lot["output_path"]) / "entrega"
        return {"lot": lot, "project": SimpleNamespace(name=name), "path": str(where),
                "missing": kept["missing"], "found": kept["found"], "photos": told,
                "files": [n for n, _ in self.delivery.files(lot["output_path"]) or []]}  # fmt: skip

    def gather(self, credential: Any, wanted: Sequence[UUID], *, best: bool) -> Gathered:
        lots = self._lots(credential, wanted)
        kept, names = self.keeper.of(lots), self.names([lot["project_id"] for lot in lots])
        rows = [self._row(t, kept[t["id"]], names.get(t["project_id"], "")) for t in lots]
        picked, every = self._best(rows)
        folders, repeated = _folders(rows), every - len(picked)
        if best:
            return self._one_of_each(rows, picked, folders, repeated)
        files = []
        for row in rows:
            lot_id, where = row["lot"]["id"], Path(row["path"])
            files += [File(lot_id, n, f"{folders[lot_id]}/{n}", where / n) for n in row["files"]]
        return Gathered(every, repeated, [self._told(rows), *files])

    def _told(self, rows: Iterable[Record]) -> File:
        return File(None, TABLE, TABLE, b"".join(self.table(rows)))

    def _best(self, rows: Sequence[Record]) -> tuple[set[tuple[UUID, str]], int]:
        """Which result of each photograph goes, and how many results there are. Lots of more
        than one project are compared too: the person put them together."""
        groups: dict[Any, list[current.Result]] = {}
        for row in rows:
            lot = row["lot"]
            for photo in row["photos"]:
                if photo["file"] is None or photo["standing"] == current.REFUSED:
                    continue
                one = current.Result(lot["id"], photo["name"], photo["standing"],
                                     photo["error_m"], lot["finished_at"], False)  # fmt: skip
                groups.setdefault(current.photograph(photo) or one.key, []).append(one)
        chosen = self._chosen({row["lot"]["project_id"] for row in rows})
        picked = set()
        for photograph, group in groups.items():
            found, _ = current.best(group, chosen.get(photograph), self.same_within_m)
            if found is not None:
                picked.add(found.key)
        return picked, sum(map(len, groups.values()))

    def _chosen(self, projects: Iterable[UUID]) -> dict[Any, tuple[UUID, str]]:
        """By photograph, the last choice a person made in any of the projects."""
        with self.uow() as store:
            rows = [row for project in projects for row in store.choices(project)]
        rows.sort(key=lambda r: r["number"])
        last = {row["photograph_sha256"]: row for row in rows}
        return {k: (r["lot_id"], r["photo"]) for k, r in last.items() if r["chosen"]}

    def _one_of_each(
        self, rows: Sequence[Record], picked: set[tuple[UUID, str]],
        folders: Mapping[UUID, str], repeated: int,
    ) -> Gathered:  # fmt: skip
        files: list[File] = []
        used: set[str] = set()
        taken = {current.photograph(p) for row in rows for p in row["photos"]
                 if (row["lot"]["id"], p["name"]) in picked}  # fmt: skip
        told = []
        for row in rows:
            lot_id, where = row["lot"]["id"], Path(row["path"])
            mine = [p for p in row["photos"] if (lot_id, p["name"]) in picked]
            left = [p for p in row["photos"] if p["file"] is None
                    and p.get("original_sha256") not in taken - {None}]  # fmt: skip
            if mine or left:
                told.append(row | {"photos": [*mine, *left]})
            files += _copies(row, [p["name"] for p in mine], folders[lot_id], used)
            if mine and LICENCES in row["files"]:
                target = f"{OF_LICENCES}/{folders[lot_id]}.txt"
                files.append(File(lot_id, LICENCES, target, where / LICENCES))
        return Gathered(len(picked), repeated, [self._told(told), *files])
