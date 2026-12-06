"""Shared by the corpus commands that read images (EPIC-023/EPIC-022): load a JSON input
and check each corpus file's size and SHA-256 once (the reference can be gigabytes)."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...domain import corpus
from ...domain.corpus.records import Asset, Manifest
from .filesystem import LocalCorpusFiles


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


def corpus_root(manifest: Manifest, root: Path | None, env: Mapping[str, str]) -> Path | None:
    """--root, or the variable the manifest names; None when neither is a folder."""
    base = root or (Path(env[manifest.root_env]) if env.get(manifest.root_env) else None)
    return base if base is not None and base.is_dir() else None
