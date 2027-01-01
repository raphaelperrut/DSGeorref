"""The package to do the photos of a lot again (EPIC-049 Lote 2, ADR-090 D4): `gather` finds, in
the folder of a finished lot, what each GeoTIFF was made from and is not an image: the manifest,
the matching with its camera, the verdict and the profiles. The photographs, the scenes, the
terrain and the AI are not in it: their names, licences and SHA-256 are.

What a photo was made from is found by the SHA-256 its provenance gives, never by the name alone;
a photo with something missing is left out, and the reason is told. Nothing is written.
"""

import hashlib
import json
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.domain import homography
from dsgeorref_geo.contexts.georeferencing.domain import output as out

from ...domain import corpus
from ...domain.corpus.reproduction import PACKAGE_VERSION
from .checking import load

DOCUMENT, RENDER = "reproducao.json", "_georref.provenance.json"
MATCHING, DELIVERED = "_georref.matching.provenance.json", "_georref_epsg_4674.tif"
GEO = Path(__file__).resolve().parents[7] / "contracts/contexts/georeferencing/geo"
OUTPUTS = "saida-cog/examples/output-profile*.json"
MATCHINGS = "correspondencias-e-homografia/examples/matching-profile*.json"
MASKS = GEO / "mascara-analitica/examples/mask-profile.example.json"
README = """PACOTE DE REPRODUÇÃO

Tem o que é preciso para refazer as fotos deste lote e conferir se saem iguais.
Não tem as fotografias, as cenas de satélite, o modelo do terreno nem os modelos
de IA: reproducao.json diz o nome, a licença e o SHA-256 de cada um (needs).

Para refazer, na pasta do DSGeorref, com as fotografias na pasta FOTOS:

  .\\infra\\lots\\lote-refazer.ps1 -Pacote ESTE_ARQUIVO.zip -Fotos FOTOS -Saida PASTA_NOVA

Cada foto refeita é comparada com a entregue e depois apagada. O relatório fica
em PASTA_NOVA\\relatorio-da-reproducao.json. Nada da entrega é mudado.
"""


class Missing(ValueError):
    """What keeps a photo out of the package."""


def sha_of(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


@dataclass
class Found:
    """What the folder of the lot has, looked at once."""

    root: Path
    files: dict[tuple[str, str], list[Path]] = field(default_factory=dict)  # folder, name
    manifests: dict[str, Path] = field(default_factory=dict)  # by digest
    shas: dict[Path, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for cascade in sorted(self.root.glob("cascata*")):
            for here, _, names in os.walk(cascade):
                for name in names:
                    if name.endswith(".json"):
                        key = (Path(here).name, name)
                        self.files.setdefault(key, []).append(Path(here) / name)
        manifests = (self.root.glob("cascata*/*/manifesto.json"),
                     self.root.glob("alternativas/*/manifest.json"))  # fmt: skip
        for path in (p for found in manifests for p in found):
            try:
                self.manifests[corpus.parse(load(path, "manifesto")).digest] = path
            except (corpus.CorpusError, KeyError, TypeError, ValueError):
                continue

    def sha(self, path: Path) -> str:
        if path not in self.shas:
            self.shas[path] = sha_of(path)
        return self.shas[path]

    def member(self, given: Mapping[str, Any], what: str) -> Path:
        """The file a provenance names as `folder/name`, by its SHA-256."""
        folder, _, name = str(given["name"]).rpartition("/")
        for path in self.files.get((folder, name), ()):
            if self.sha(path) == given["sha256"]:
                return path
        raise Missing(f"{what} não está mais na pasta do lote")


def _by_digest(paths: Iterable[Path], read: Any, digest: str) -> Path | None:
    for path in paths:
        try:
            if read(load(path, "perfil")).sha256 == digest:
                return path
        except (ValueError, KeyError, TypeError):  # another kind of document
            continue
    return None


def _project(found: Found, candidate: Path) -> Path:
    """Of its own cascade; one that only completed another leaves it to that one (ADR-091)."""
    own = found.root / candidate.relative_to(found.root).parts[0] / "completar.json"
    others = sorted(found.root.glob("cascata*/completar.json"))
    told = next((p for p in (own, *others) if p.is_file()), own)
    try:
        path = Path(str(load(told, "completar.json")["Projeto"]))
    except (corpus.CorpusError, KeyError, TypeError):
        raise Missing("falta o completar.json da cascata") from None
    if not path.is_file():
        raise Missing("o projeto da câmera não está mais no servidor")
    return path


def _attempt(
    found: Found, candidate: Path, verdict: Path, render: Mapping[str, Any]
) -> dict[str, Path]:
    """The files of the attempt a photo came from, by the name they have in the package."""
    run = load(candidate.parent / "run.json", "run.json")
    manifest = found.manifests.get(str(run.get("corpus_digest")))
    if manifest is None:
        raise Missing("o manifesto da tentativa não está mais na pasta do lote")
    wanted = next(p["sha256"] for p in render["policies"] if p["kind"] == "output_profile")
    output = _by_digest(sorted(GEO.glob(OUTPUTS)), out.parse_output_profile, wanted)
    if output is None:
        raise Missing("esta versão do sistema não tem mais o perfil de saída usado")
    files = {
        "manifesto.json": manifest,
        "candidatos/run.json": candidate.parent / "run.json",
        "vereditos/verify.json": verdict.parent / "verify.json",
        "perfil-saida.json": output,
        "perfil-mascara.json": MASKS,
        "projeto.json": _project(found, candidate),
    }
    around = [
        *candidate.parents[1].glob("perfis/*.json"),
        *candidate.parents[1].glob("perfil*.json"),
    ]
    around += [*candidate.parents[2].glob("perfil*.json"), *sorted(GEO.glob(MATCHINGS))]
    digest = str(run["profile"]["sha256"])
    if matching := _by_digest(around, homography.parse_profile, digest):
        files["perfil-casamento.json"] = matching
    if missing := [name for name, path in files.items() if not path.is_file()]:
        raise Missing(f"falta {', '.join(missing)}")
    return files


def _needs(rows: Iterable[tuple[str, Any, Any, Any]], known: Mapping[str, Any]) -> list[Any]:
    """What has to be at hand to do it again, each once, with its origin and licence."""
    needs = {
        (role, str(sha)): {"role": role, "name": name, "sha256": sha,
                           "origin": known.get(str(sha), {}).get("origin"),
                           "license": license_ or known.get(str(sha), {}).get("license")}
        for role, name, sha, license_ in rows
    }  # fmt: skip
    return [needs[key] for key in sorted(needs)]


def _used(render: Mapping[str, Any], folder: Path, manifest: Path, pair_id: str) -> list[Any]:
    """The photograph, the scene, the terrain and the AI of a photo: (role, name, SHA, licence)."""
    licence = next((p["id"] for p in render["policies"] if p["kind"] == "dem_license"), None)
    rows = [(i["role"], i["name"], i["sha256"], licence if i["role"] == "dem_tile" else None)
            for i in render["inputs"] if i["role"] in ("target", "dem_tile")]  # fmt: skip
    known = corpus.parse(load(manifest, "manifesto"))
    scene = next(p.reference_asset_id for p in known.pairs if p.pair_id == pair_id)
    asset = next(a for a in known.assets if a.asset_id == scene)
    rows.append(("reference", Path(asset.path).name, asset.sha256, None))
    if model := load(folder / "run.json", "run.json")["runner"]["model"]:
        name = f"{model['name']}-{model['version']}"
        rows.append(("model", name, model["sha256"], model["license"]))
    return rows


def _photo(found: Found, reports: Path, name: str, files: dict[str, Path]) -> tuple[Any, list[Any]]:
    """The row of a photo and what it used; its files go to `files`, by the name in the package."""
    record = reports / f"{name}{RENDER}"
    render = load(record, "proveniência")
    inputs = {i["role"]: i for i in render["inputs"]}
    candidate = found.member(inputs["candidate"], "o casamento")
    verdict = found.member(inputs["verdict"], "o veredito")
    attempt = "-".join(candidate.parent.relative_to(found.root).parts)
    mine = {f"tentativas/{attempt}/{k}": p
            for k, p in _attempt(found, candidate, verdict, render).items()}  # fmt: skip
    pair = candidate.stem
    for path in (candidate, candidate.with_name(f"{pair}.camera.json"),
                 candidate.with_name(f"{pair}.gcps.json")):  # fmt: skip
        if path.is_file():
            mine[f"tentativas/{attempt}/candidatos/{path.name}"] = path
    mine[f"tentativas/{attempt}/vereditos/{verdict.name}"] = verdict
    delivered = next(i for i in render["artifact_set"]["items"] if i["name"].endswith(DELIVERED))
    used = _used(render, candidate.parent, mine[f"tentativas/{attempt}/manifesto.json"], pair)
    mine[f"proveniencia/{record.name}"] = record
    beside = reports / f"{name}{MATCHING}"
    if beside.is_file():
        mine[f"proveniencia/{beside.name}"] = beside
    files.update(mine)
    row = {
        "name": name,
        "attempt": attempt,
        "pair_id": pair,
        "photograph": {k: inputs["target"][k] for k in ("name", "sha256")},
        "delivered": {k: delivered[k] for k in ("name", "sha256")},
        "libraries": render["activity"]["runner"]["libraries"],
    }
    return row, used


def gather(
    root: Path, title: str, reports: Path | None = None
) -> tuple[dict[str, Any], dict[str, Path]]:
    """`reproducao.json` and, by the name each has in the package, the files it goes with.
    `reports`: where the provenance is, `entrega/relatorios` when not given."""
    reports = reports or root / "entrega/relatorios"
    found, files = Found(root), dict[str, Path]()
    photos, records, left = [], [], []
    for path in sorted(reports.glob(f"*{RENDER}")):
        name = path.name.removesuffix(RENDER)
        if name.endswith("_georref.matching"):
            continue
        try:
            row, told = _photo(found, reports, name, files)
        except (Missing, corpus.CorpusError, KeyError, TypeError, StopIteration) as error:
            why = (
                str(error)
                if isinstance(error, Missing | corpus.CorpusError)
                else "registro ilegível"
            )
            left.append({"name": name, "reason": why})
            continue
        photos.append(row)
        records += told
    try:
        package = json.loads((reports.parent / "pacote.json").read_text(encoding="utf-8"))
        known = {row["sha256"]: row for row in package["left_out"] if row["sha256"]}
    except (OSError, ValueError, KeyError, TypeError):
        known = {}
    document = {
        "schema_version": PACKAGE_VERSION,
        "lot": title,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "photos": photos,
        "attempts": [{"id": a} for a in sorted({p["attempt"] for p in photos})],
        "needs": _needs(records, known),
        "left_out": left,
        "files": [{"name": n, "bytes": p.stat().st_size, "sha256": found.sha(p)}
                  for n, p in sorted(files.items())],
    }  # fmt: skip
    return document, files


def items(
    root: Path, title: str, reports: Path | None = None
) -> tuple[dict[str, Any], list[tuple[str, Path | bytes]]]:
    """The whole package, ready to go in a zip; without photos there is nothing to send."""
    document, files = gather(root, title, reports)
    text = json.dumps(document, ensure_ascii=False, indent=1) + "\n"
    head = [("LEIA-ME.txt", README.encode("utf-8")), (DOCUMENT, text.encode("utf-8"))]
    return document, [*head, *sorted(files.items())] if document["photos"] else []
