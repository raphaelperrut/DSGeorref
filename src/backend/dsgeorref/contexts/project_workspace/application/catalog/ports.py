"""Ports for the BC-003 workspace services (Lote 2). Adapters implement them."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, BinaryIO, Protocol
from uuid import UUID

Record = dict[str, Any]


@dataclass(frozen=True)
class Credential:
    """Opaque caller credential; `request` carries browser provenance for mutations."""

    secret: str
    kind: str
    request: Any = None


class Authorizer(Protocol):
    """BC-002 decision for each call: authenticate, authorize, throttle. Returns the actor."""

    def authorize(
        self, credential: Credential, operation: str, project: UUID | None, *, mutation: bool
    ) -> UUID: ...

    def member_projects(self, account: UUID) -> list[UUID]:
        """The ones the account is in and the ones open to everybody."""
        ...

    def standing(self, project: UUID, account: UUID) -> Record:
        """`visibility` (public or private) and `role` of the account in the project."""
        ...

    def grant_owner(self, project: UUID, account: UUID) -> None: ...


@dataclass(frozen=True)
class StoredObject:
    sha256: str
    size_bytes: int


class ObjectStore(Protocol):
    def put(self, source: BinaryIO) -> StoredObject: ...


# Open a workspace entry inside its registered root, never following symlinks.
SourceOpener = Callable[[UUID, str, str], AbstractContextManager[BinaryIO]]
# List one directory level of a registered root (None is the root itself).
EntryLister = Callable[[UUID, str, str | None], list[Any]]
