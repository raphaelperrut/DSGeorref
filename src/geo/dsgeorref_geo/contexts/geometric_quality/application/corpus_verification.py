"""Verify a corpus against its files (EPIC-021 Lote 2): nothing is trusted by name.

`verify` parses and validates the manifest, then, through the `CorpusFiles` port, checks
that every asset and ground-truth file exists under the corpus root with the declared
size and SHA-256, and that each ground-truth file is valid and agrees with the manifest
(same ids, same target and reference hashes, same number of points). The result is a
report and an exit code: 0 everything verifies, 3 the corpus has problems, 1 the
manifest itself is unusable.
"""

from collections.abc import Mapping
from typing import Any, Protocol

from ..domain import corpus
from ..domain.corpus.gcp import gcp_violations, parse_gcp_set
from ..domain.corpus.records import GcpSet, Manifest

OK, PROBLEMS, UNUSABLE = 0, 3, 1


class CorpusFiles(Protocol):
    def size(self, relative: str) -> int | None: ...

    def sha256(self, relative: str) -> str: ...

    def read_json(self, relative: str) -> Any: ...


def _check_file(files: CorpusFiles, key: str, path: str, size: int, sha: str) -> str | None:
    found = files.size(path)
    if found is None:
        return f"{key}: arquivo ausente: {path}"
    if found != size:
        return f"{key}: tamanho {found} difere do declarado {size}"
    if files.sha256(path) != sha:
        return f"{key}: SHA-256 difere do declarado"
    return None


def _check_gcp(files: CorpusFiles, manifest: Manifest, entry: GcpSet) -> list[str]:
    where = f"gabarito {entry.gcp_set_id}"
    try:
        gcp = parse_gcp_set(files.read_json(entry.path))
    except (corpus.CorpusError, ValueError) as error:
        return [f"{where}: {error}"]
    out = gcp_violations(gcp)
    sha = {a.asset_id: a.sha256 for a in manifest.assets}
    expected = (entry.gcp_set_id, entry.target_asset_id, entry.reference_asset_id, entry.points)
    if (gcp.gcp_set_id, gcp.target_asset_id, gcp.reference_asset_id, len(gcp.points)) != expected:
        out.append(f"{where}: ids ou número de pontos diferem do manifesto")
    if (gcp.target_sha256, gcp.reference_sha256) != (
        sha.get(gcp.target_asset_id),
        sha.get(gcp.reference_asset_id),
    ):
        out.append(f"{where}: hashes de alvo ou referência diferem do manifesto")
    return out


def verify(document: Mapping[str, Any], files: CorpusFiles) -> tuple[dict[str, Any], int]:
    try:
        manifest = corpus.parse(document)
    except corpus.CorpusError as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    problems = corpus.violations(manifest)
    entries = [(a.asset_id, a.path, a.bytes, a.sha256) for a in manifest.assets]
    for key, path, size, sha in entries:
        problem = _check_file(files, key, path, size, sha)
        problems += [problem] if problem else []
    for entry in manifest.gcp_sets:
        file_problem = None
        if files.size(entry.path) is None:
            file_problem = f"{entry.gcp_set_id}: arquivo ausente: {entry.path}"
        elif files.sha256(entry.path) != entry.sha256:
            file_problem = f"{entry.gcp_set_id}: SHA-256 difere do declarado"
        problems += [file_problem] if file_problem else _check_gcp(files, manifest, entry)
    report = {
        "ok": not problems,
        "corpus_id": manifest.corpus_id,
        "corpus_version": manifest.corpus_version,
        "corpus_digest": manifest.digest,
        "checked": {"assets": len(manifest.assets), "gcp_sets": len(manifest.gcp_sets)},
        "problems": problems,
    }
    return report, OK if not problems else PROBLEMS
