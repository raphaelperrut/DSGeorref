"""Which matcher made a candidate, when it was not the classic one (EPIC-050 Lote 2).

A candidate made by an AI matcher (BC-009) says which matcher, which capability of the
ProcessingPlan, which ModelPack (id, version and digest), which runtime and version, and
how deterministic it is. Georeferencing only records it: whether the pack could run was
decided by BC-009 before the matcher was ever built, and the candidate is judged by the
same SGV as any other. A classic candidate carries no matcher record (schema 1.1.0 or
1.2.0, as before); an AI candidate is schema 1.3.0.
"""

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from .errors import GeoreferencingError
from .fields import choice, field

MATCHER_KEYS = (
    "matcher_id",
    "matcher_version",
    "capability",
    "pack_id",
    "pack_version",
    "pack_sha256",
    "runtime",
    "runtime_version",
    "determinism_level",
)
DETERMINISM = ("DETERMINISTIC", "SEEDED", "BOUNDED_NONDETERMINISTIC")
IDENT = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
CAPABILITY = re.compile(IDENT.pattern[:-1] + "@" + SEMVER.pattern[1:])
HEX64 = re.compile(r"^[a-f0-9]{64}$")
RUNTIME_VERSION = re.compile(r"^[0-9][0-9A-Za-z.+-]{0,31}$")
PATTERNS = {
    "matcher_id": IDENT,
    "matcher_version": SEMVER,
    "capability": CAPABILITY,
    "pack_id": IDENT,
    "pack_version": SEMVER,
    "pack_sha256": HEX64,
    "runtime": IDENT,
    "runtime_version": RUNTIME_VERSION,
}


@dataclass(frozen=True)
class MatcherUse:
    matcher_id: str
    matcher_version: str
    capability: str  # capability_id@version of the ProcessingPlan catalog
    pack_id: str
    pack_version: str
    pack_sha256: str
    runtime: str
    runtime_version: str
    determinism_level: str


def parse_matcher_use(record: Any, where: str) -> MatcherUse:
    if not isinstance(record, Mapping) or set(record) != set(MATCHER_KEYS):
        raise GeoreferencingError(f"{where}: matcher com chaves faltando ou inesperadas")
    for key, pattern in PATTERNS.items():
        if not pattern.match(field(record, key, str, where)):
            raise GeoreferencingError(f"{where}: matcher.{key} fora do formato")
    choice(record, "determinism_level", where, DETERMINISM)
    return MatcherUse(**{key: str(record[key]) for key in MATCHER_KEYS})


def matcher_use_document(use: MatcherUse) -> dict[str, str]:
    return {key: str(value) for key, value in asdict(use).items()}
