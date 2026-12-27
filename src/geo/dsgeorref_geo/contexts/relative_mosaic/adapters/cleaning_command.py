"""`dsgeorref ops lot-clean FOLDER --profile FILE --preview FILE [--analysis DIR] [--recomputable]
[--kind ID ...] [--keep GLOB ...] [--free-gb GB]` and then `ops lot-clean FOLDER --profile FILE
--accept FILE --out FILE [--idle-min MIN]` (EPIC-103 Lote 2, ADR-077 D4, REQ-RMQ-004): giving the
disk back, in two steps.

--preview changes nothing. It says which files would leave, what the disk gets back (a file with
another name gives nothing) and how to have it all again, in order. Without options only the
`disposable` leave; --recomputable, or the name of a kind, is the order for the others. The
delivery, what is still needed and what nobody knows can never be chosen. --keep keeps what
matches, and one that matches nothing is refused; --free-gb takes the
cheapest to redo until so much is given back.

--accept removes exactly the files of that preview. It is refused, and nothing is removed, when
the state of the lot, the catalogue or one of those files is not as it was, or when something in
the lot changed in the last --idle-min minutes (10), because it may be running. The record
(`lot-cleanup` 1.0.0) is written to --out before the first file goes, and again at the end.
Exit 0 done; 3 nothing to remove, the quota was not reached or some file did not go; 1 refused.
"""

import json
import time
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..domain.cleaning import REMOVABLE, Wish, choose, redo_plan
from ..domain.persistence import File, freed, matches, on_disk
from ..domain.profile import MosaicError
from .building import write_json
from .inventory_command import ANALYSIS, CASCADE, DELIVERED, Lot, cascades, read_lot

OK, PART, UNUSABLE = 0, 3, 1
CLEANUP_VERSION = "1.0.0"
GB = 1024**3
RECORDS = "limpezas"  # where the script keeps the previews and the records


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _wish(options: Mapping[str, Any]) -> Wish:
    free = options.get("free_gb")
    if free is not None and not 0 < float(free) <= 1_000_000:
        raise MosaicError("--free-gb maior que 0")
    return Wish(
        bool(options.get("recomputable")),
        tuple(options.get("kind") or ()),
        tuple(str(k).replace("\\", "/") for k in options.get("keep") or ()),
        None if free is None else int(float(free) * GB),
    )


def _pictured(lot: Lot, *kinds: str) -> set[str]:
    names = [f.path.rsplit("/", 1)[1] for k in kinds for f in lot.by_kind.get(k, [])]
    return {n.split("_georref_")[0] for n in names if n.endswith(".tif")}


def _only_copies(lot: Lot) -> set[str]:
    """The pictures of a delivered photo that has none in the delivery that stays: the ones in
    metres and, without them, those of the attempts are the last there are."""
    names = [f.path.rsplit("/", 1)[1] for f in lot.by_kind.get("delivery", [])]
    delivered = {n.removesuffix(DELIVERED) for n in names if n.endswith(DELIVERED)}
    last = delivered - _pictured(lot, "delivery", "output")
    held = set()
    for kinds, photos in (
        (("technical_images",), last),
        (("attempt_images", "late_images"), last - _pictured(lot, "technical_images")),
    ):
        alone = tuple(f"/{n}_georref_" for n in photos)
        held |= {f.path for k in kinds for f in lot.by_kind.get(k, [])
                 if any(a in f.path for a in alone)}  # fmt: skip
    return held


def _row(kind: Mapping[str, Any], these: list[File], classes: Mapping[str, str]) -> dict[str, Any]:
    return {"id": kind["id"], "class": classes[kind["id"]], "files": len(these),
            "bytes": on_disk(these), "freed_bytes": freed(these)}  # fmt: skip


def _preview(root: Path, options: Mapping[str, Any]) -> dict[str, Any]:
    lot, wish = read_lot(root, options), _wish(options)
    for glob in wish.keep:  # one that misses would let go what a person wanted to keep
        if not any(matches(f.path, [glob]) for f in lot.files):
            raise MosaicError(f"--keep não casa com nenhum arquivo do lote: {glob}")
    held = _only_copies(lot)
    by_kind = {k: [f for f in v if f.path not in held] for k, v in lot.by_kind.items()}
    classes = lot.classes()
    chosen = choose(by_kind, classes, lot.catalogue, wish)
    files = [(kind["id"], f) for kind, these in chosen for f in these]
    back = freed(f for _, f in files)
    short = 0 if wish.free_bytes is None else max(0, wish.free_bytes - back)
    analysis = options.get("analysis")
    return {
        "schema_version": CLEANUP_VERSION, "status": "preview", "created_at": _now(),
        "folder": str(root.resolve()),
        "analysis": None if not analysis else str(Path(analysis).resolve()),
        "profile": lot.profile, "state": lot.state,
        "wish": {"recomputable": wish.recomputable, "kinds": list(wish.kinds),
                 "keep": list(wish.keep), "free_bytes": wish.free_bytes},
        "kinds": [_row(kind, these, classes) for kind, these in chosen],
        "freed_bytes": back, "short_bytes": short, "only_copies_kept": sorted(held),
        "redo": redo_plan(chosen, by_kind, lot.catalogue),
        "files": [{"path": f.path, "kind": k, "bytes": f.bytes, "changed_ns": f.changed}
                  for k, f in files],
        "finished_at": None, "removed": 0, "failed": [],
    }  # fmt: skip


def _place(root: Path, analysis: Path | None, path: str) -> Path:
    """Where a listed file is; never outside the folders of the lot."""
    first, _, rest = path.partition("/")
    base, inside = root, path
    if first == ANALYSIS and analysis is not None:
        base, inside = analysis, rest
    elif first == CASCADE and cascades(root) == [root]:
        inside = rest
    found = base / inside
    if not found.resolve().is_relative_to(base.resolve()):
        raise MosaicError(f"fora da pasta do lote: {path}")
    return found


def _idle(files: Iterable[File], minutes: float) -> None:
    since = time.time_ns() - int(minutes * 60e9)
    recent = [f.path for f in files if f.changed > since and f"{RECORDS}/" not in f.path]
    if recent:
        raise MosaicError(
            f"o lote mudou há menos de {minutes:g} minutos ({recent[0]}): pode estar rodando"
        )


def _own_preview(root: Path, seen: Mapping[str, Any]) -> None:
    if seen["schema_version"] != CLEANUP_VERSION or seen["status"] != "preview":
        raise MosaicError("--accept espera uma prévia do lot-clean")
    if seen["folder"] != str(root.resolve()):
        raise MosaicError(f"a prévia é de outra pasta: {seen['folder']}")


def _unchanged(lot: Lot, rows: Iterable[Mapping[str, Any]]) -> None:
    """Each file of the preview is as it was, and may still leave."""
    classes, held = lot.classes(), _only_copies(lot)
    now = {f.path: (k, f.bytes, f.changed) for k, these in lot.by_kind.items() for f in these}
    for row in rows:
        path = row["path"]
        if now.get(path) != (row["kind"], row["bytes"], row["changed_ns"]):
            raise MosaicError(f"mudou desde a prévia, faça outra: {path}")
        if classes.get(row["kind"]) not in REMOVABLE or path in held:
            raise MosaicError(f"não pode sair: {path}")


def _still(root: Path, seen: Mapping[str, Any], options: Mapping[str, Any]) -> list[Path]:
    """The files of the preview, if everything is as it was when a person saw it."""
    _own_preview(root, seen)
    analysis = Path(seen["analysis"]) if seen["analysis"] else None
    lot = read_lot(root, {"profile": options["profile"], "analysis": analysis})
    minutes = options.get("idle_min")
    _idle(lot.files, 10.0 if minutes is None else float(minutes))
    if lot.profile != seen["profile"] or lot.state != seen["state"]:
        raise MosaicError("o lote ou o catálogo mudou desde a prévia: faça outra")
    _unchanged(lot, seen["files"])
    return [_place(root, analysis, row["path"]) for row in seen["files"]]


def _remove(paths: list[Path], rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Removes each; one that does not go is told, and the others go on."""
    failed = []
    for path, row in zip(paths, rows, strict=True):
        try:
            path.unlink()
        except OSError as error:
            failed.append({"path": row["path"], "why": type(error).__name__})
    return failed


def _accept(root: Path, options: Mapping[str, Any]) -> dict[str, Any]:
    out = options.get("out")
    if not out:
        raise MosaicError("--accept exige --out, o registro da limpeza")
    record = Path(out)
    if record.exists():
        raise MosaicError(f"{record.name} já existe")
    seen = json.loads(Path(options["accept"]).read_text(encoding="utf-8-sig"))
    paths = _still(root, seen, options)
    made = {**seen, "status": "started", "created_at": _now()}
    record.parent.mkdir(parents=True, exist_ok=True)
    write_json(record, made)
    failed = _remove(paths, seen["files"])
    gone = len(paths) - len(failed)
    made |= {"status": "done", "finished_at": _now(), "removed": gone, "failed": failed}
    write_json(record, made)
    return made


def clean_file(root: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: profile, analysis, recomputable, kind, keep, free_gb, preview, accept, out,
    idle_min."""
    try:
        if options.get("accept"):
            made = _accept(root, options)
            written, ok = options["out"], not made["failed"]
        else:
            made = _preview(root, options)
            written = Path(options["preview"])
            if written.exists():
                raise MosaicError(f"{written.name} já existe")
            written.parent.mkdir(parents=True, exist_ok=True)
            write_json(written, made)
            ok = bool(made["files"]) and not made["short_bytes"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"nada foi apagado: {error}"]}, UNUSABLE
    brief = {k: v for k, v in made.items() if k not in ("schema_version", "profile", "files")}
    return {"ok": ok, "written": str(written), "files": len(made["files"]), **brief}, (
        OK if ok else PART
    )
