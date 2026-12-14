"""Reads what a georeferencing run left on disk, as the contexts published it (EPIC-030
Lote 3): the corpus manifest (EPIC-021), the run of `ops georef-run` (BC-006), the
verdicts of `ops georef-verify` (BC-007) and the provenance of `ops georef-provenance`
(BC-013); and checks the image files under the corpus root.

Everything is bound to everything else, or refused:
- the run and the verdicts are about this manifest (its canonical SHA-256) and the same
  matching profile;
- a verdict judges this very candidate (the canonical SHA-256 of the candidate);
- the provenance names these candidate and verdict files (SHA-256 of their bytes) and
  this image (its registered SHA-256).
Paths of the manifest are confined to the corpus root; one that leaves it is refused.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dsgeorref.contexts.artifact_provenance.domain import provenance as prov

from ...domain.results import ResultError

CHUNK = 1 << 20
FILE_PROBLEM = "arquivo ausente ou com SHA-256 diferente do manifesto"


class Unusable(ValueError):
    """An input that cannot be used at all: nothing is reported."""


def load(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Unusable(f"{what} ilegível: {path.name}") from error


def canonical_sha256(document: Any) -> str:
    """The digest the manifest, the candidates and the verdicts are known by: sorted keys,
    no spaces, ASCII."""
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class Run:
    manifest: Mapping[str, Any]
    digest: str
    run: Mapping[str, Any]
    verify: Mapping[str, Any]


def open_run(manifest_path: Path, candidates: Path, verdicts: Path) -> Run:
    manifest = load(manifest_path, "manifesto")
    if not isinstance(manifest, Mapping) or not {"assets", "pairs", "storage"} <= set(manifest):
        raise Unusable("manifesto sem assets, pares ou storage")
    digest = canonical_sha256(manifest)
    run = load(candidates / "run.json", "run.json")
    verify = load(verdicts / "verify.json", "verify.json")
    if not isinstance(run, Mapping) or not isinstance(verify, Mapping):
        raise Unusable("run.json ou verify.json não é um objeto")
    if run.get("corpus_digest") != digest or verify.get("corpus_digest") != digest:
        raise Unusable("candidatos ou vereditos de outro corpus (corpus_digest)")
    if verify.get("run_profile") != run.get("profile"):
        raise Unusable("os vereditos são de outra rodada (perfil de matching)")
    return Run(manifest, digest, run, verify)


def corpus_root(manifest: Mapping[str, Any], root: Path | None, env: Mapping[str, str]) -> Path:
    """--root, or the variable the manifest names; refused when neither is a folder."""
    variable = str(manifest["storage"].get("root_env", ""))
    base = root or (Path(env[variable]) if env.get(variable) else None)
    if base is None or not base.is_dir():
        raise Unusable(f"raiz do corpus indisponível: use --root ou {variable}")
    return base.resolve()


def unavailable_detail(root: Path, relative: str, sha256: str) -> str | None:
    """Why the image file cannot be the registered one, or None when it is."""
    path = (root / relative).resolve()
    if path != root and root not in path.parents:
        raise Unusable(f"caminho fora da raiz do corpus: {relative}")
    if not path.is_file():
        return f"arquivo ausente: {relative}"
    if file_sha256(path) != sha256:
        return f"SHA-256 diferente do registrado no manifesto: {relative}"
    return None


def attempt_documents(
    folders: tuple[Path, Path, Path], window_source: str, pair_id: str, image_sha256: str
) -> tuple[dict[str, Any], dict[str, Any], prov.Provenance]:
    """The candidate, the verdict and the provenance of one attempt, bound together."""
    paths = (folders[0] / f"{pair_id}.json", folders[1] / f"{pair_id}.json")
    name = f"georef-{window_source}-{pair_id}"
    try:
        candidate, verdict = load(paths[0], "candidato"), load(paths[1], "veredito")
        record = prov.parse_provenance(load(folders[2] / f"{name}.json", "proveniência"))
    except (Unusable, prov.ProvenanceError) as error:
        raise ResultError(str(error)) from error
    if not isinstance(candidate, dict) or not isinstance(verdict, dict):
        raise ResultError("candidato ou veredito não é um objeto")
    if verdict.get("candidate_sha256") != canonical_sha256(candidate):
        raise ResultError("o veredito é de outro candidato")
    items = {i.name: i.sha256 for i in record.items}
    if (
        record.artifact_set_id != name
        or items.get(f"candidatos/{pair_id}.json") != file_sha256(paths[0])
        or items.get(f"vereditos/{pair_id}.json") != file_sha256(paths[1])
    ):
        raise ResultError("a proveniência é de outros candidato ou veredito")
    if [i.sha256 for i in record.inputs if i.role == "target"] != [image_sha256]:
        raise ResultError("a proveniência é de outra imagem")
    return candidate, verdict, record


def render_lineage(renders: Path, pair_id: str, image_sha256: str, candidates: Path) -> str | None:
    """The provenance SHA-256 of the render of an accepted image (georef-render, EPIC-044
    Lote 3), bound to this image and this candidate; None when it was not rendered. The
    render's summary names each pair's provenance file (the photo's original name); an
    older render has a folder per pair."""
    path = renders / pair_id / "provenance.json"
    summary = renders / "render.json"
    if summary.is_file():
        named = load(summary, "resumo da renderização").get("provenance_files", {})
        path = renders / named[pair_id] if pair_id in named else path
    if not path.is_file():
        return None
    try:
        record = prov.parse_provenance(load(path, "proveniência da renderização"))
    except (Unusable, prov.ProvenanceError) as error:
        raise ResultError(str(error)) from error
    roles = {i.role: i.sha256 for i in record.inputs}
    if record.operation != "render" or roles.get("target") != image_sha256:
        raise ResultError("a renderização é de outra imagem")
    if roles.get("candidate") != file_sha256(candidates / f"{pair_id}.json"):
        raise ResultError("a renderização é de outro candidato")
    return record.sha256
