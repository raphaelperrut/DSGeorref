"""Entry points of `dsgeorref ops corpus-verify` and `ops corpus-report` (EPIC-021 Lote 2).

`verify_file` reads the manifest, finds the corpus root (`--root`, or the environment
variable the manifest names) and runs the verification; `report_file` prints the
stratification report of a valid manifest. Both return (report, exit code): 0 ok,
3 problems, 1 unusable input.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...application.corpus_verification import UNUSABLE, verify
from ...domain import corpus
from .filesystem import LocalCorpusFiles, OutsideRoot


def _load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise corpus.CorpusError(f"manifesto ilegível: {path.name}") from error


def verify_file(
    manifest: Path, root: Path | None, env: Mapping[str, str]
) -> tuple[dict[str, Any], int]:
    try:
        document = _load(manifest)
        variable = str(document.get("storage", {}).get("root_env", ""))
    except (corpus.CorpusError, AttributeError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    base = root or (Path(env[variable]) if env.get(variable) else None)
    if base is None or not base.is_dir():
        return {
            "ok": False,
            "problems": [f"raiz do corpus indisponível: use --root ou {variable}"],
        }, UNUSABLE
    try:
        return verify(document, LocalCorpusFiles(base))
    except OutsideRoot as error:
        return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE


def report_file(manifest: Path) -> tuple[dict[str, Any], int]:
    try:
        parsed = corpus.validate(corpus.parse(_load(manifest)))
    except corpus.CorpusError as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    return corpus.report(parsed), 0
