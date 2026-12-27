"""Shared by the corpus commands that read images (EPIC-023/EPIC-022): load a JSON input
and check each corpus file's size and SHA-256 once (the reference can be gigabytes);
read a georef-run candidate checked against its contract and the manifest; pick the
pairs a command was asked for."""

import json
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, TypeVar

from dsgeorref_geo.contexts.georeferencing.domain import homography

from ...domain import corpus
from ...domain.corpus.records import Asset, Manifest, Pair
from .filesystem import LocalCorpusFiles

Item = TypeVar("Item")


def load(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise corpus.CorpusError(f"{what} ilegível: {path.name}") from error


class Checked:
    def __init__(self, files: LocalCorpusFiles) -> None:
        self.files, self.seen = files, dict[str, bool]()

    def ok(self, asset: Asset) -> bool:
        if asset.path not in self.seen:
            size = self.files.size(asset.path)
            same = size == asset.bytes and self.files.sha256(asset.path) == asset.sha256
            self.seen[asset.path] = same
        return self.seen[asset.path]


def told(what: str, items: Sequence[Item]) -> Iterator[Item]:
    """The items, saying on stderr how many are done: who waits sees it move (EPIC-113)."""
    for k, item in enumerate(items):
        print(f"{what}: {k}/{len(items)} fotos", file=sys.stderr, flush=True)
        yield item
    print(f"{what}: {len(items)}/{len(items)} fotos", file=sys.stderr, flush=True)


def corpus_root(manifest: Manifest, root: Path | None, env: Mapping[str, str]) -> Path | None:
    """--root, or the variable the manifest names; None when neither is a folder."""
    base = root or (Path(env[manifest.root_env]) if env.get(manifest.root_env) else None)
    return base if base is not None and base.is_dir() else None


def candidate_document(folder: Path, pair_id: str, expected: tuple[str, str]) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((folder / f"{pair_id}.json").read_text(encoding="utf-8"))
    parsed = homography.parse_candidate(document)
    if (
        parsed.candidate_id != pair_id
        or (parsed.target_sha256, parsed.reference_sha256) != expected
    ):
        raise corpus.CorpusError("candidato de outro par ou de outros arquivos")
    return document


def selected(manifest: Manifest, wanted: Iterable[str]) -> list[Pair]:
    """The pairs asked for (all when none), in manifest order; an unknown id is refused."""
    wanted = list(wanted)
    known = {p.pair_id for p in manifest.pairs}
    if unknown := sorted(set(wanted) - known):
        raise corpus.CorpusError(f"par inexistente no corpus: {', '.join(unknown)}")
    return [p for p in manifest.pairs if not wanted or p.pair_id in wanted]
