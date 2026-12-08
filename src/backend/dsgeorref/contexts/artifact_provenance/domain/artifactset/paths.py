"""Safe relative paths inside an ArtifactSet (SPEC-005 §7).

A path is a locator inside the set, never an identity and never a host path: relative,
in Unicode NFC, `/`-separated, without empty, `.` or `..` segments, control characters,
backslashes, Windows reserved names or a segment ending in a dot or a space, within a
budget of 255 bytes per segment and 1024 per path. The names the bundle itself uses
(`manifest.json`, `publication-record.json`) are reserved at its root.
"""

import re
import unicodedata

from .errors import ArtifactSetError

RESERVED_ROOT = frozenset({"manifest.json", "publication-record.json"})
WINDOWS = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.IGNORECASE)
SEGMENT_BYTES, PATH_BYTES = 255, 1024


def _segment(segment: str, path: str) -> None:
    if segment in ("", ".", ".."):
        raise ArtifactSetError("PATH_UNSAFE", f"segmento vazio, . ou .. em {path!r}")
    if any(ord(c) < 32 or ord(c) == 127 for c in segment) or "\\" in segment or ":" in segment:
        raise ArtifactSetError("PATH_UNSAFE", f"caractere proibido em {path!r}")
    if WINDOWS.match(segment) or segment[-1] in ". ":
        raise ArtifactSetError(
            "PATH_UNSAFE", f"nome reservado ou terminado em ponto/espaço: {path!r}"
        )
    if len(segment.encode("utf-8")) > SEGMENT_BYTES:
        raise ArtifactSetError("PATH_UNSAFE", f"segmento longo demais em {path!r}")


def safe_relative(path: str) -> tuple[str, ...]:
    """The segments of `path`, refused unless it is a safe relative locator."""
    if not isinstance(path, str) or not path:
        raise ArtifactSetError("PATH_UNSAFE", "caminho ausente")
    if unicodedata.normalize("NFC", path) != path:
        raise ArtifactSetError("PATH_UNSAFE", f"caminho fora da forma NFC: {path!r}")
    if path.startswith("/") or len(path.encode("utf-8")) > PATH_BYTES:
        raise ArtifactSetError("PATH_UNSAFE", f"caminho absoluto ou longo demais: {path!r}")
    segments = tuple(path.split("/"))
    for segment in segments:
        _segment(segment, path)
    if len(segments) == 1 and segments[0] in RESERVED_ROOT:
        raise ArtifactSetError("PATH_UNSAFE", f"nome reservado do bundle: {path!r}")
    return segments
