"""`dsgeorref ops lot-reproduce PACKAGE --photos DIR ... --out DIR [--photo NAME ...]
[--delivered DIR] [--dem DIR] [--matching --scenes DIR ... --pack-dir DIR ...] [--keep]
[--profile FILE]` (EPIC-049 Lote 2, ADR-090 D5, REQ-SDR-004).

Does the photos of a reproduction package again and says how alike they are. Always the image: the
GeoTIFF again, from the matching in the package, which has to be the same file. With --matching,
the points too, by the AI that found them (or without it, when there was none), over the same
scene; what counts there is how many metres apart the photo falls.

The photographs, scenes and AI are looked for by name in the folders given and only used with the
SHA-256 the package says. They come into OUT as one more name of the same file, or as a copy on
another disk, and leave at the end. What is made again leaves too, photo by photo, unless --keep:
the report stays, in `relatorio-da-reproducao.json`. The delivery is never touched; with
--delivered, a file that is not the same is compared with it pixel by pixel.

Exit 0 every photo is as alike as the profile asks; 3 one is not, or could not be done; 1 unusable.
"""

import json
import os
import shutil
import zipfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import rasterio

from dsgeorref_geo.contexts.georeferencing.adapters.camera.setup import INDEX

from ...domain import corpus
from ...domain.corpus import reproduction as rp
from .checking import load, told
from .masking import masks_file
from .rendering import render_file
from .reproduction_package import DOCUMENT, Missing, sha_of
from .running import ExternalRun, run_file

OK, PROBLEMS, UNUSABLE = 0, 3, 1
REPORT = "relatorio-da-reproducao.json"
PROFILE = Path(__file__).resolve().parents[7] / "infra/reproduction-profiles/reproducao-0.1.0.json"
BLOCK = 1 << 11
Matcher = Callable[[Mapping[str, Any]], ExternalRun | None]  # of the runner that was recorded


@dataclass
class Shelf:
    """The files a person has, by name; each is only what it should be by its SHA-256."""

    folders: list[Path]
    names: dict[str, list[Path]] = field(default_factory=dict)
    shas: dict[Path, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for folder in self.folders:
            for here, _, names in os.walk(folder):
                for name in names:
                    self.names.setdefault(name.lower(), []).append(Path(here) / name)

    def find(self, name: str, sha256: str) -> Path:
        there = self.names.get(name.lower(), [])
        for path in there:
            if path not in self.shas:
                self.shas[path] = sha_of(path)
            if self.shas[path] == sha256:
                return path
        why = "tem outro conteúdo" if there else "não está nas pastas informadas"
        raise Missing(f"{name} {why}")


@dataclass(frozen=True)
class Work:
    package: Path  # opened
    out: Path
    shelf: Shelf
    profile: rp.ReproductionProfile
    delivered: Path | None
    dem: Path | None
    matcher: Matcher | None
    keep: bool


def _opened(package: Path, into: Path) -> dict[str, Any]:
    """Only the files its document names, each with the SHA-256 it says."""
    if not zipfile.is_zipfile(package):
        raise corpus.CorpusError("o pacote não é um zip")
    with zipfile.ZipFile(package) as archive:
        try:
            document = rp.parse_package(json.loads(archive.read(DOCUMENT)))
            for row in document["files"]:
                target = into / row["name"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(row["name"]))
                if sha_of(target) != row["sha256"]:
                    raise corpus.CorpusError(f"{row['name']} mudou depois de o pacote ser feito")
        except KeyError as error:
            raise corpus.CorpusError(f"o pacote está incompleto: {error}") from error
    return document


def _place(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return
    try:
        os.link(source, target)
    except OSError:  # another disk, or one without links
        shutil.copyfile(source, target)


def _assets(work: Work, folder: Path, pair_id: str, roles: tuple[str, ...]) -> Path:
    """The files of the pair where its manifest says; the root they are under."""
    manifest = corpus.validate(corpus.parse(load(folder / "manifesto.json", "manifesto")))
    pair = next(p for p in manifest.pairs if p.pair_id == pair_id)
    wanted = {"target": pair.target_asset_id, "reference": pair.reference_asset_id}
    root = work.out / "arquivos"
    for asset in manifest.assets:
        if asset.asset_id in {wanted[role] for role in roles}:
            source = work.shelf.find(Path(asset.path).name, asset.sha256)
            _place(source, root / asset.path)
    return root


def _project(work: Work, folder: Path) -> Path:
    path = folder / "projeto.json"
    if work.dem is None:
        return path
    document = load(path, "projeto")
    document["dem"] |= {"folder": str(work.dem), "mirror": str(work.dem / INDEX)}
    other = folder / "projeto-aqui.json"
    other.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return other


@contextmanager
def _passing(folder: Path, keep: bool) -> Iterator[Path]:
    folder.mkdir(parents=True)
    try:
        yield folder
    finally:
        if not keep:
            shutil.rmtree(folder, ignore_errors=True)


def _pixels(one: Path, other: Path) -> dict[str, Any]:
    """How much of the picture is not the same, when both cover the same ground."""
    with rasterio.open(one) as a, rasterio.open(other) as b:
        if (a.shape, a.count, a.transform, a.crs) != (b.shape, b.count, b.transform, b.crs):
            return {"class": rp.DIFFERENT, "why": "other_grid"}
        differ, most = 0, 0
        for row in range(0, a.height, BLOCK):
            window = rasterio.windows.Window(0, row, a.width, min(BLOCK, a.height - row))
            gap = np.abs(a.read(window=window).astype("int64") - b.read(window=window))
            differ, most = differ + int((gap > 0).sum()), max(most, int(gap.max(initial=0)))
        total = a.height * a.width * a.count
    found = rp.SAME_PIXELS if differ == 0 else rp.DIFFERENT
    return {"class": found, "why": None, "pixels_differ": round(differ / total, 6), "most": most}


def _image(work: Work, photo: Mapping[str, Any]) -> dict[str, Any]:
    folder = work.package / "tentativas" / photo["attempt"]
    root = _assets(work, folder, photo["pair_id"], ("target",))
    with _passing(work.out / "imagens" / photo["name"], work.keep) as made:
        report, _ = render_file(
            folder / "manifesto.json",
            (folder / "candidatos", folder / "vereditos"),
            folder / "perfil-saida.json",
            made,
            {
                "root": root,
                "pairs": [photo["pair_id"]],
                "project": _project(work, folder),
                "flat": True,
            },
        )
        again = made / photo["delivered"]["name"]
        if not again.is_file():
            why = [*report.get("problems", []), *report.get("not_rendered", {}).values()]
            raise Missing("; ".join(str(w) for w in why) or "o GeoTIFF não saiu")
        record = next(p for p in made.glob("*_georref.provenance.json"))
        libraries = load(record, "proveniência")["activity"]["runner"]["libraries"]
        told_env = rp.environment(photo["libraries"], libraries)
        sha = sha_of(again)
        found = {"sha256": sha, "environment": told_env}
        if sha == photo["delivered"]["sha256"]:
            return {"class": rp.IDENTICAL, "why": None, **found}
        before = _delivered(work, photo)
        if before is None:
            return {"class": rp.DIFFERENT, "why": "not_the_same_file", **found}
        return {**_pixels(before, again), **found}


def _delivered(work: Work, photo: Mapping[str, Any]) -> Path | None:
    if work.delivered is None:
        return None
    given = photo["delivered"]
    there = (p for p in work.delivered.rglob(given["name"]) if sha_of(p) == given["sha256"])
    return next(there, None)


def _matching(work: Work, photo: Mapping[str, Any], matcher: Matcher) -> dict[str, Any]:
    folder = work.package / "tentativas" / photo["attempt"]
    if not (folder / "perfil-casamento.json").is_file():
        raise Missing("o pacote não tem o perfil do casamento desta foto")
    pair = photo["pair_id"]
    root = _assets(work, folder, pair, ("target", "reference"))
    run = load(folder / "candidatos/run.json", "run.json")
    before = load(folder / f"candidatos/{pair}.json", "candidato")
    external = matcher(run["runner"])
    with _passing(work.out / "casamentos" / photo["name"], work.keep) as made:
        masks = None
        if run["target_mask"] == "analysis_mask":
            masks = made / "mascaras"
            profile = folder / "perfil-mascara.json"
            masks_file(folder / "manifesto.json", profile, masks, root, {}, [pair])
        report, _ = run_file(
            folder / "manifesto.json", folder / "perfil-casamento.json", made / "pontos", root, {},
            [pair], None, masks, external,
        )  # fmt: skip
        row: dict[str, Any] = next(iter(report.get("pairs", [])), {})
        if "status" not in row:
            raise Missing(str(row.get("problem") or report.get("problems") or "não rodou"))
        after = load(made / f"pontos/{pair}.json", "candidato")
    then = next(r for r in run["pairs"] if r["pair_id"] == pair)
    same_mask = then.get("mask", {}).get("sha256") == row.get("mask", {}).get("sha256")
    recorded = run["runner"]["libraries"] | before["determinism"]["libraries"]
    now = report["runner"]["libraries"]
    return {
        **rp.compared(before, after, work.profile),
        "inliers": {"then": before["correspondences"]["inliers"],
                    "now": after["correspondences"]["inliers"]},
        "same_mask": same_mask,
        "device": {"then": run["runner"]["device"]["kind"],
                   "now": report["runner"]["device"]["kind"]},
        "environment": rp.environment(recorded, now),
    }  # fmt: skip


def _tried(again: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """One photo that cannot be done never stops the others."""
    try:
        return again()
    except (Missing, ValueError, OSError, KeyError, StopIteration, RuntimeError) as error:
        why = str(error) if isinstance(error, ValueError | RuntimeError | OSError) else repr(error)
        return {"class": rp.NOT_DONE, "why": why}


def _row(work: Work, photo: Mapping[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {"name": photo["name"], rp.IMAGE: _tried(lambda: _image(work, photo))}
    matcher = work.matcher
    if matcher is not None:
        row[rp.MATCHING] = _tried(lambda: _matching(work, photo, matcher))
    levels = [level for level in rp.CLASSES if level in row]
    return row | {"ok": all(work.profile.holds(lv, row[lv]["class"]) for lv in levels)}


def _chosen(document: Mapping[str, Any], names: list[str]) -> list[dict[str, Any]]:
    if unknown := sorted(set(names) - {p["name"] for p in document["photos"]}):
        raise corpus.CorpusError(f"foto fora do pacote: {', '.join(unknown)}")
    return [p for p in document["photos"] if not names or p["name"] in names]


def _begun(package: Path, options: Mapping[str, Any]) -> tuple[Work, dict[str, Any]]:
    """Everything that can be refused is, before anything is written in the folder."""
    out, given = Path(options["out"]), Path(options.get("profile") or PROFILE)
    profile = rp.parse_reproduction_profile(load(given, "perfil da reprodução"))
    if out.exists() and any(out.iterdir()):
        raise corpus.CorpusError("--out deve ser uma pasta nova ou vazia")
    folders = [Path(p) for p in (*options["photos"], *(options.get("scenes") or ()))]
    if apart := [str(p) for p in folders if not p.is_dir()]:
        raise corpus.CorpusError(f"pasta não encontrada: {', '.join(apart)}")
    out.mkdir(parents=True, exist_ok=True)
    try:
        document = _opened(package, out / "pacote")
        document["photos"] = _chosen(document, list(options.get("photo") or ()))
    except (ValueError, OSError, zipfile.BadZipFile):
        shutil.rmtree(out / "pacote", ignore_errors=True)
        raise
    paths = {k: Path(options[k]) if options.get(k) else None for k in ("delivered", "dem")}
    work = Work(out / "pacote", out, Shelf(folders), profile, paths["delivered"], paths["dem"],
                options.get("matcher"), bool(options.get("keep")))  # fmt: skip
    return work, document


def reproduce_file(package: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: photos and scenes (folders), out, photo (names), delivered, dem, keep, profile
    and `matcher`, which builds the AI of a recorded runner (None: only the images)."""
    try:
        work, document = _begun(package, options)
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    try:
        rows = [_row(work, photo) for photo in told("fotos refeitas", document["photos"])]
    finally:
        for name in ("arquivos", "pacote"):
            shutil.rmtree(work.out / name, ignore_errors=True)
    levels = [rp.IMAGE, *([rp.MATCHING] if work.matcher else [])]
    report = {
        "schema_version": rp.REPORT_VERSION,
        "ok": all(row["ok"] for row in rows),
        "package_sha256": sha_of(package),
        "lot": document["lot"],
        "profile": {"id": work.profile.profile_id, "close_max_m": work.profile.close_max_m},
        "summary": {level: {c: sum(row[level]["class"] == c for row in rows)
                            for c in rp.CLASSES[level]} for level in levels},
        "photos": rows,
        "left_out": document["left_out"],
    }  # fmt: skip
    text = json.dumps(report, ensure_ascii=False, indent=1) + "\n"
    (work.out / REPORT).write_text(text, encoding="utf-8")
    return report, OK if report["ok"] else PROBLEMS
