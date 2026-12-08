"""The TIFF layout of a COG, read from its bytes (EPIC-044 Lote 2): the validator does not
take GDAL's word that a file is cloud optimized.

- The header carries GDAL's structural metadata ghost: IFDs before data, row-major block
  order, block leader and trailer, and no known incompatible edition.
- Walking the IFD chain (classic TIFF and BigTIFF): every IFD comes before every tile it
  points to, and every IFD is tiled (TileOffsets), never stripped.
"""

import mmap
import struct
from dataclasses import dataclass
from pathlib import Path

GHOST = {
    "LAYOUT": "IFDS_BEFORE_DATA",
    "BLOCK_ORDER": "ROW_MAJOR",
    "BLOCK_LEADER": "SIZE_AS_UINT4",
    "BLOCK_TRAILER": "LAST_4_BYTES_REPEATED",
    "KNOWN_INCOMPATIBLE_EDITION": "NO",
}
TILE_OFFSETS, STRIP_OFFSETS = 324, 273
SIZES = {3: 2, 4: 4, 16: 8}  # SHORT, LONG, LONG8
MAX_IFDS = 64


@dataclass(frozen=True)
class Layout:
    ghost: dict[str, str]
    ifd_offsets: tuple[int, ...]
    first_data: int | None
    stripped: bool


class _Reader:
    def __init__(self, data: bytes | mmap.mmap) -> None:
        self.data = data
        self.order = {b"II": "<", b"MM": ">"}[data[:2]]
        self.big = struct.unpack(self.order + "H", data[2:4])[0] == 43

    def unpack(self, fmt: str, offset: int) -> tuple[int, ...]:
        return struct.unpack_from(self.order + fmt, self.data, offset)

    def header(self) -> tuple[int, int]:
        """The first IFD offset and where the header ends."""
        if self.big:
            return self.unpack("Q", 8)[0], 16
        return self.unpack("I", 4)[0], 8

    def values(self, kind: int, count: int, field: int) -> list[int]:
        size = SIZES.get(kind)
        if size is None:
            return []
        inline = 8 if self.big else 4
        offset = field if count * size <= inline else self.pointer(field)
        fmt = {2: "H", 4: "I", 8: "Q"}[size]
        return list(self.unpack(f"{count}{fmt}", offset))

    def pointer(self, field: int) -> int:
        return self.unpack("Q" if self.big else "I", field)[0]

    def ifd(self, offset: int) -> tuple[dict[int, list[int]], int]:
        """Data-offset tags of one IFD and the next IFD offset."""
        count_fmt, entry, head = ("Q", 20, 8) if self.big else ("H", 12, 2)
        (count,) = self.unpack(count_fmt, offset)
        tags: dict[int, list[int]] = {}
        for n in range(count):
            at = offset + head + n * entry
            tag, kind = self.unpack("HH", at)
            number = self.unpack("Q" if self.big else "I", at + 4)[0]
            if tag in (TILE_OFFSETS, STRIP_OFFSETS):
                tags[tag] = self.values(kind, number, at + (12 if self.big else 8))
        return tags, self.pointer(offset + head + count * entry)


def _ghost(data: bytes | mmap.mmap, start: int) -> dict[str, str]:
    text = data[start : start + 1024].split(b"\x00", 1)[0].decode("ascii", "replace")
    pairs = (line.strip().split("=", 1) for line in text.splitlines() if "=" in line)
    return {pair[0]: pair[1] for pair in pairs}


def read_layout(path: Path) -> Layout:
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        return _layout(data)


def _layout(data: mmap.mmap) -> Layout:
    reader = _Reader(data)
    offset, end = reader.header()
    ghost = _ghost(data, end)
    offsets: list[int] = []
    data_offsets: list[int] = []
    stripped = False
    while offset and len(offsets) < MAX_IFDS:
        offsets.append(offset)
        tags, offset = reader.ifd(offset)
        stripped = stripped or STRIP_OFFSETS in tags
        data_offsets += [v for v in tags.get(TILE_OFFSETS, []) if v]
    first = min(data_offsets) if data_offsets else None
    return Layout(ghost, tuple(offsets), first, stripped)


def layout_problems(path: Path) -> list[str]:
    try:
        layout = read_layout(path)
    except (KeyError, struct.error, ValueError, OSError) as error:
        return [f"estrutura TIFF ilegível: {error}"]
    problems = [
        f"cabeçalho: {key} deveria ser {value}"
        for key, value in GHOST.items()
        if layout.ghost.get(key) != value
    ]
    if layout.stripped:
        problems.append("há IFD em faixas (strips), não em blocos")
    if layout.first_data is None or max(layout.ifd_offsets) >= layout.first_data:
        problems.append("os IFDs não vêm todos antes dos dados")
    return problems
