"""Entry points of `dsgeorref ops corpus-verify`, `corpus-report` (EPIC-021 Lote 2) and
`corpus-gate` (Lote 4); `georef_file` is `ops georef-run` (EPIC-023 Lote 4, see running.py);
`georef_verify_file` is `ops georef-verify` (EPIC-024 Lote 4, see verifying.py);
`corpus_baseline_file` is `ops corpus-baseline` (EPIC-028 Lote 2, see baselining.py).

`verify_file` reads the manifest, finds the corpus root (`--root`, or the environment
variable the manifest names) and runs the verification; `report_file` prints the
stratification report of a valid manifest; `gate_file` runs the promotion gate on a
benchmark result under a promotion profile. All return (report, exit code): 0 ok or
promoted, 3 problems or rejected, 1 unusable input.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from ...application.corpus_verification import UNUSABLE, verify
from ...domain import corpus
from .baselining import baseline_file
from .demonstrating import demo_file
from .evaluating import evaluate_file
from .evaluating_search import search_evaluate_file
from .filesystem import LocalCorpusFiles, OutsideRoot
from .masking import masks_file
from .provenancing import provenance_file
from .rendering import render_file
from .running import run_file
from .searching import search_file
from .verifying import verify_file as sgv_verify_file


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


def gate_file(
    manifest: Path,
    results: list[Path],
    profile: Path,
    sentinels: Path,
    baseline: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Gate 2.0 (EPIC-028 Lote 3): the deciding split's result plus the results carrying
    sentinel verdicts, the sentinel set and the baseline the profile pins by the SHA-256 of
    their files."""
    try:
        parsed = corpus.validate(corpus.parse(_load(manifest)))
        outcomes = [corpus.parse_result(_load(r)) for r in results]
        limits = corpus.parse_profile(_load(profile))
        sentinel_bytes = _bytes(sentinels)
        baseline_bytes = None if baseline is None else _bytes(baseline)
        evidence = corpus.Evidence(
            corpus.parse_sentinels(json.loads(sentinel_bytes)),
            hashlib.sha256(sentinel_bytes).hexdigest(),
            None if baseline_bytes is None else json.loads(baseline_bytes),
            None if baseline_bytes is None else hashlib.sha256(baseline_bytes).hexdigest(),
        )
        decision = corpus.decide(parsed, outcomes, limits, evidence)
    except (corpus.CorpusError, ValueError) as error:
        return {"decision": corpus.REJECT, "problems": [str(error)]}, UNUSABLE
    return decision, 0 if decision["decision"] == corpus.PROMOTE else 3


def _bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise corpus.CorpusError(f"arquivo ilegível: {path.name}") from error


def corpus_baseline_file(manifest: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    return baseline_file(manifest, options)


def georef_file(
    manifest: Path,
    profile: Path,
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
    pairs: Iterable[str] = (),
    search: Path | None = None,
    masks: Path | None = None,
) -> tuple[dict[str, Any], int]:
    return run_file(manifest, profile, out, root, env, pairs, search, masks)


def georef_masks_file(
    manifest: Path,
    profile: Path,
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
    pairs: Iterable[str] = (),
) -> tuple[dict[str, Any], int]:
    """`ops georef-masks` (EPIC-045 Lote 2), see masking.py."""
    return masks_file(manifest, profile, out, root, env, pairs)


def georef_evaluate_file(
    manifest: Path,
    candidates: Path,
    root: Path | None,
    env: Mapping[str, str],
    verdicts: Path | None = None,
    result: tuple[Path, str] | None = None,
    camera: tuple[Path | None, ...] = (None, None),
) -> tuple[dict[str, Any], int]:
    """`camera`: the georef project and the folder of the poses (EPIC-111 Lote 5), and the
    folder of a reference graph (EPIC-053 Lote 4)."""
    return evaluate_file(manifest, candidates, root, env, verdicts, result, camera)


def georef_verify_file(
    manifest: Path,
    candidates: Path,
    sgv_profile: Path,
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
    masks: Path | str | None = None,
) -> tuple[dict[str, Any], int]:
    found = None if masks is None else Path(masks)
    return sgv_verify_file(manifest, candidates, sgv_profile, out, root, env, found)


def georef_provenance_file(
    manifest: Path, folders: tuple[Path, Path], out: Path, context: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    return provenance_file(manifest, folders, out, context)


def georef_search_file(
    manifest: Path,
    profile: Path,
    out: Path,
    sheet: str,
    root: Path | None,
    env: Mapping[str, str],
    pairs: Iterable[str] = (),
) -> tuple[dict[str, Any], int]:
    return search_file(manifest, profile, out, sheet, root, env, pairs)


def georef_search_evaluate_file(
    manifest: Path, search: Path, root: Path | None, env: Mapping[str, str]
) -> tuple[dict[str, Any], int]:
    return search_evaluate_file(manifest, search, root, env)


def georef_render_file(
    manifest: Path,
    folders: tuple[Path, Path],
    profile: Path,
    out: Path,
    options: Mapping[str, Any],
) -> tuple[dict[str, Any], int]:
    """`ops georef-render` (EPIC-044 Lote 2), see rendering.py."""
    return render_file(manifest, folders, profile, out, options)


def georef_render_demo_file(
    manifest: Path, profile: Path, out: Path, options: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`ops georef-render-demo` (EPIC-044 Lote 3), see demonstrating.py."""
    return demo_file(manifest, profile, out, options)
