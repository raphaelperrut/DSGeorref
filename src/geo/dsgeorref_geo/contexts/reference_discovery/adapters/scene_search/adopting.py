"""`dsgeorref ops scene-store-adopt STORE --lots DIR... --catalogues FILE` (EPIC-061 Lote 1,
ADR-093 D6): the scenes that lots already done downloaded, kept for the next ones.

Under each DIR, down to `DEPTH` folders, a lot is a folder with a search of its scenes
(`cbers/busca`, `cascata*/rodada-*/busca`). A file of it is only kept when that search says the
address it came from, its size is the one the catalogue gave, and its SHA-256 is the one the
ledger of the lot wrote, when it did. Nothing is downloaded, copied nor moved: the store gets
another name of the same file, and a lot with the same content as one kept gets the name of it,
which gives its space back. Called again, it changes nothing.
Exit 0 all; 3 some file could not be kept (`problems`); 1 unusable input.
"""

import json
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from ...domain.scenes.errors import SceneError
from ...domain.sources import StacConfig, parse_stac_config
from ..sources.indexing import file_sha256
from .storing import SceneStore

OK, SOME, UNUSABLE = 0, 3, 1
DEPTH = 4
FIRST, ROUNDS = "cbers", "cascata*/rodada-*"
SEARCH, LEDGERS = "busca/reference-search.json", ("cbers", "alternativas/*")


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _configs(path: Path) -> dict[str, StacConfig]:
    return {c["source_id"]: parse_stac_config(_read(path.parent / c["provider"]))
            for c in _read(path)["sources"] if c["kind"] == "stac"}  # fmt: skip


def _searched(lot: Path) -> list[Path]:
    """The folders of the lot with a search and the scenes it brought."""
    return [p for p in (lot / FIRST, *sorted(lot.glob(ROUNDS))) if (p / SEARCH).is_file()]


def _lots(folder: Path, store: Path, depth: int = DEPTH) -> Iterator[Path]:
    if folder == store or folder.is_symlink():
        return
    if _searched(folder):
        yield folder
    elif depth:
        for below in sorted(p for p in folder.iterdir() if p.is_dir()):
            try:
                yield from _lots(below, store, depth - 1)
            except PermissionError:
                continue


def _named(lot: Path) -> str | None:
    """The name the server gave the lot in the scripts; None for one made by hand."""
    try:
        name = _read(lot / "pedido.json").get("Lote")
    except (OSError, ValueError, AttributeError):
        return None
    return name if isinstance(name, str) and name else None


def _written(lot: Path) -> dict[str, set[str]]:
    """By scene, the SHA-256 of its own file in the ledgers of the lot."""
    found: dict[str, set[str]] = {}
    for where in LEDGERS:
        for path in lot.glob(f"{where}/aquisicao.json"):
            for entry in _read(path)["entries"]:
                if entry["state"] in ("downloaded", "provided"):
                    found.setdefault(entry["scene_id"], set()).add(entry["evidence"]["sha256"])
    return found


def _files(place: Path) -> Iterator[tuple[Path, Mapping[str, Any]]]:
    """Each scene file of a place, with the scene of the search it is of: in its own folder, or
    named as the scene, its bands side by side."""
    scenes = [s for s in _read(place / SEARCH)["scenes"] if "://" in str(s["url"])]
    for path in sorted((place / "cenas").rglob("*")):
        if path.suffix.lower() not in (".tif", ".tiff") or ".quarentena" in path.parts:
            continue
        of = [s for s in scenes if path.name.startswith(s["scene_id"])]
        if of:
            yield path, max(of, key=lambda s: len(s["scene_id"]))


def _adopt(
    store: SceneStore, path: Path, scene: Mapping[str, Any], config: StacConfig | None,
    written: set[str],
) -> tuple[int, int]:  # fmt: skip
    """(Bytes of the file, bytes the disk gets back)."""
    if config is None:
        raise SceneError("fonte sem catálogo")
    folder, own = str(scene["url"]).rsplit("/", 1)
    content, kind = file_sha256(path), config.capabilities.classes[config.class_id]
    if path.name == own:
        if scene["size_bytes"] not in (None, content[1]):
            raise SceneError("o tamanho não é o do catálogo")
        if written and content[0] not in written:
            raise SceneError("o conteúdo não é o que o lote registrou ao baixar")
    if kind.rights is None:
        raise SceneError("fonte sem registro de direitos")
    rights = kind.rights.document()
    rights |= {"license": kind.license_id, "redistribution": kind.redistribution}
    about = {"url": f"{folder}/{path.name}", "file": path.name, "scene_id": scene["scene_id"],
             "source_id": scene["source_id"], "class_id": config.class_id,
             "provider_id": config.capabilities.provider_id}  # fmt: skip
    before = path.stat()
    if not store.keep(path, about, rights, content, "adopted"):
        raise SceneError("não pôde ser guardada (o motivo está acima)")
    alone = before.st_nlink == 1 and path.stat().st_ino != before.st_ino
    return content[1], content[1] if alone else 0


def _of_lot(store: Path, lot: Path, configs: Mapping[str, StacConfig]) -> dict[str, Any]:
    mine, written = SceneStore(store, _named(lot)), _written(lot)
    kept, freed, scenes, problems = 0, 0, set(), []
    for place in _searched(lot):
        for path, scene in _files(place):
            try:
                size, back = _adopt(mine, path, scene, configs.get(scene["source_id"]),
                                    written.get(scene["scene_id"], set()))  # fmt: skip
            except (OSError, ValueError) as error:
                problems.append(f"{path}: {error}")
                continue
            kept, freed = kept + size, freed + back
            scenes.add(scene["scene_id"])
    return {"lot": str(lot), "scenes": sorted(scenes), "bytes": kept, "freed_bytes": freed,
            "problems": problems}  # fmt: skip


def adopt_file(
    store: Path, folders: Sequence[Path], catalogues: Path
) -> tuple[dict[str, Any], int]:
    try:
        configs = _configs(catalogues)
        missing = [str(f) for f in folders if not f.is_dir()]
        if missing:
            raise ValueError(f"pasta não encontrada: {', '.join(missing)}")
        lots = list(dict.fromkeys(p for f in folders for p in _lots(f.absolute(), store)))
        rows = [_of_lot(store, lot, configs) for lot in lots]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    problems = [p for row in rows for p in row.pop("problems")]
    files = store / "arquivos"
    stored = sum(p.stat().st_size for p in files.rglob("*") if p.is_file())
    report = {"ok": not problems, "store": str(store), "lots": rows, "stored_bytes": stored,
              "freed_bytes": sum(r["freed_bytes"] for r in rows), "problems": problems}  # fmt: skip
    return report, SOME if problems else OK
