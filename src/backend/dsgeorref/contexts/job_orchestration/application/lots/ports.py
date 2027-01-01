"""What the queue of lots needs from outside (EPIC-113 Lote 3)."""

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.lots.searching import Search

Record = dict[str, Any]


class KeptStore(Protocol):
    """What finished lots delivered (EPIC-037)."""

    def results(self, lots: Sequence[UUID]) -> dict[UUID, Record]:
        """What is kept of each lot, of the ones there is something of."""
        ...

    def kept_photos(self, lot_id: UUID) -> list[Record]: ...
    def keep(self, lot_id: UUID, result: Record, photos: Sequence[Record]) -> Record: ...
    def forget(self, lot_id: UUID) -> None: ...


@dataclass(frozen=True)
class Project:
    """A project with finished lots, for who looks at the history."""

    id: UUID
    name: str
    opens: bool
    changes: bool


class FoundStore(Protocol):
    """The history of the lots (EPIC-037)."""

    def finished_projects(self) -> list[UUID]: ...
    def search(
        self,
        projects: Sequence[Project],
        asked: Search | None,
        after: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[Record]: ...
    def count(self, projects: Sequence[Project], asked: Search | None) -> int: ...


class LotStore(KeptStore, FoundStore, Protocol):
    def now(self) -> datetime: ...
    def get(self, lot_id: UUID, *, lock: bool = False) -> Record | None: ...
    def insert(self, lot: Record) -> Record: ...
    def update(self, lot: Record, changes: Record) -> Record: ...
    def of_project(self, project: UUID) -> list[Record]: ...
    def at(self, output: str) -> Record | None: ...
    def photo_folders(self) -> list[str]: ...
    def finished(self) -> list[Record]: ...
    def waiting(self) -> list[Record]: ...
    def last_finished(self, limit: int) -> list[Record]: ...
    def next_arrival(self) -> int: ...
    def replay(self, operation: str, actor: UUID, key: str, payload: Record) -> UUID | None: ...
    def remember(
        self, operation: str, actor: UUID, key: str, payload: Record, lot_id: UUID
    ) -> None: ...
    def reviews(self, lot_id: UUID) -> list[Record]:
        """The last decision on each photo of the lot."""
        ...

    def review(self, decision: Record) -> None: ...


LotUnitOfWork = Callable[[], AbstractContextManager[LotStore]]


class LotAuthorizer(Protocol):
    def authenticate(self, credential: Any) -> UUID: ...
    def authorize(
        self, credential: Any, operation: str, project: UUID | None, *, mutation: bool
    ) -> UUID: ...
    def permitted(
        self, credential: Any, project: UUID, actions: Sequence[str]
    ) -> frozenset[str]: ...


@dataclass(frozen=True)
class Server:
    """Where things are on this computer now; the folders can change on the screen."""

    paths: Mapping[str, str]
    folder: Path  # of the installation
    gpu: bool


class Surroundings(Protocol):
    def server(self) -> Server: ...
    def entry(self, credential: Any, address: str) -> str:
        """The entry of an address someone typed."""
        ...

    def folder(self, credential: Any, entry: str) -> Path: ...
    def region(self, text: str) -> Record:
        """`label`, `sheets` to search around and, when it is not one place, `others`."""
        ...

    def space(self, photos: Path, gsd_m: float, copied: int) -> Record | None:
        """What the lot needs of the disk, with a copy of `copied` bytes of the photos, or None
        when it could not be told."""
        ...

    def names(self, projects: Sequence[UUID]) -> Mapping[UUID, str]: ...
    def inpe_email(self, account: UUID) -> str | None: ...


class Running(Protocol):
    """A lot being processed; its lines come as they are said."""

    pid: int

    def lines(self) -> Iterator[str]: ...
    def poll(self) -> int | None: ...
    def stop(self) -> None: ...


class Launcher(Protocol):
    def start(self, lot: Record, server: Server, email: str) -> Running: ...
    def clear(self, lot: Record) -> None:
        """Make sure nothing of a lot interrupted by a hard stop is still running."""
        ...

    def bring(self, lot: Record, go_on: Callable[[], bool]) -> Path | None:
        """The folder the scripts read the photos from: a copy when they are on another disk;
        None when `go_on` said to stop."""
        ...

    def drop(self, lot: Record) -> None:
        """The copy goes away; the photos themselves are never touched."""
        ...

    def counts(self, output: Path) -> tuple[int | None, int | None]: ...
