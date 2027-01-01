"""What is known of a scene file kept for the next lots (EPIC-061, ADR-093, REQ-CAC-001).

`stored-scene` 1.0.0: one address of a provider, the content it gave (SHA-256) and the rights
record that came with it. `stored-scene-use` 1.0.0: a lot that has that content. A document
that breaks its form is refused, and the scene is downloaded as if it were not there.
"""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import SceneError

STORED_VERSION = "1.0.0"
USE_VERSION = "1.0.0"
ORIGINS = ("downloaded", "adopted")
HEX64 = re.compile(r"[a-f0-9]{64}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}")
ADDRESS = re.compile(r"https?://[^?#\s]+")  # no query: one could carry an e-mail or a key
TEXTS = ("scene_id", "source_id", "provider_id", "class_id", "stored_at")
KEYS = {"schema_version", "url", "sha256", "bytes", "file", "rights", "origin", *TEXTS}


@dataclass(frozen=True)
class Stored:
    url: str
    sha256: str
    size: int
    file: str


def address_key(url: str) -> str:
    """The name of the record of an address."""
    return hashlib.sha256(url.encode()).hexdigest()


def may_keep(rights: Mapping[str, Any]) -> bool:
    """Fail closed: only what its owner says may be kept."""
    return rights.get("cache") == "allowed"


def stored_document(
    scene: Mapping[str, str],
    rights: Mapping[str, Any],
    content: tuple[str, int],
    more: str,
    at: str,
) -> dict[str, Any]:
    """`scene`: url, file, scene_id, source_id, provider_id and class_id; `content`: SHA-256 and
    size; `more`: the origin."""
    document = {
        "schema_version": STORED_VERSION, **scene, "sha256": content[0], "bytes": content[1],
        "rights": dict(rights), "origin": more, "stored_at": at,
    }  # fmt: skip
    parse_stored(document, scene["url"])
    return document


def parse_stored(document: Any, url: str) -> Stored:
    """The record of `url`; refused when it is of another address or may not be kept."""
    if not isinstance(document, Mapping) or set(document) != KEYS:
        raise SceneError("cena guardada: registro com chaves inválidas")
    d = document
    checks = (
        d["schema_version"] == STORED_VERSION,
        d["url"] == url and bool(ADDRESS.fullmatch(url)),
        isinstance(d["sha256"], str) and bool(HEX64.fullmatch(d["sha256"])),
        type(d["bytes"]) is int and d["bytes"] > 0,
        isinstance(d["file"], str) and bool(NAME.fullmatch(d["file"])),
        d["origin"] in ORIGINS,
        isinstance(d["rights"], Mapping) and may_keep(d["rights"]),
        all(isinstance(d[k], str) and d[k] for k in TEXTS),
    )
    if not all(checks):
        raise SceneError("cena guardada: registro malformado")
    return Stored(url, d["sha256"], d["bytes"], d["file"])


def use_document(sha256: str, lot: str | None, file: str, at: str) -> dict[str, Any]:
    return {"schema_version": USE_VERSION, "sha256": sha256, "lot": lot, "file": file, "at": at}


def use_key(lot: str | None, file: str) -> str:
    """The same lot is one use, whatever the times it runs; without a name, its file is."""
    return hashlib.sha256((lot or file).encode()).hexdigest()[:16]
