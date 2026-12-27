"""`dsgeorref ops georef-render MANIFEST --candidates DIR --verdicts DIR --output-profile FILE
--out DIR [--root DIR] [--capture FILE] [--pair ID ...] [--project FILE]` (EPIC-044 Lote 2,
ADR-042; --project, EPIC-111 Lote 4).

Renders the georeferenced outputs of every photo the SGV accepted in a run: for each
positive pair (or each one named by --pair) whose verdict is `accepted` and judges that
very candidate, `OUT/` gets, named after the photo's original file name (producing.Names:
`<name>_georref_epsg_<code>.tif`, `<name>_georref.render.json`, ...), the output grid, the
technical COG (reference CRS), the
delivery COG (EPSG:4674), their validity masks, `render.json` and `provenance.json` (Lote
3: BC-013 artifact set `render-<window source>-<pair>`, from the photo asset and the
candidate and verdict of `georef-<window source>-<pair>`), each COG validated before it
is published (producing.py), the verdict itself (`sgv-verdict.json`) and the publication
request (EPIC-046 Lote 3): `ops artifactset-publish OUT --request
OUT/<name>_georref.publication-request.json --root ROOT` makes it an ArtifactSet, the SGV gate
reading that verdict. Only accepted photos become COGs: a rejected or
reviewable one is listed in `not_rendered` with its verdict, never rendered; since EPIC-059
Lote 7 (ADR-062 D22) a reviewable one becomes an orthophoto when the project's ortho profile
lets it through (`accept_reviewable`) and the rule chooses the orthophoto for it. With
`--flat-reviewable` (EPIC-101, ADR-075 D16) a reviewable one on ground too flat for the
orthophoto is rendered by the homography when its camera is plausible: it is a proposal, that
`ops neighbour-confirm` compares with the neighbours before it counts.

With `--project FILE` (EPIC-111 Lote 4, ADR-062), the rule of the project chooses the
product of each accepted photo from the `<pair>.camera.json` of `ops camera-fit`: the
orthophoto (camera and terrain model, carrying the model's licence and attribution) or
the homography, with the reason; only the chosen one is rendered (camera/choosing.py).
Without it, every photo gets the homography, as before.

A photo that cannot be rendered (file missing or changed, refused by the output profile,
invalid output, destination already there) is told apart with its problem and never
holds back the rest of the run. Exit 0 every accepted photo rendered; 3 some photo apart;
1 unusable input (nothing rendered).
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from dsgeorref_geo.contexts.georeferencing.adapters.camera.choosing import ProductChooser
from dsgeorref_geo.contexts.georeferencing.adapters.output.producing import Names, render_photo
from dsgeorref_geo.contexts.georeferencing.domain import homography
from dsgeorref_geo.contexts.georeferencing.domain import output as out

from ...domain import corpus, sgv
from ...domain.corpus.records import Manifest
from .checking import corpus_root, load, told
from .filesystem import LocalCorpusFiles, OutsideRoot
from .graph_rendering import GraphSources, Source, own, sources_of

OK, PROBLEMS, UNUSABLE = 0, 3, 1


def _inputs(
    manifest_path: Path, folders: tuple[Path, Path], profile: Path, capture: Path | None
) -> tuple[Manifest, Mapping[str, Any], out.OutputProfile, out.CaptureMetadata | None]:
    manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
    run = load(folders[0] / "run.json", "run.json")
    summary = load(folders[1] / "verify.json", "verify.json")
    if (
        run.get("corpus_digest") != manifest.digest
        or summary.get("corpus_digest") != manifest.digest
    ):
        raise corpus.CorpusError("candidatos ou vereditos de outro corpus (corpus_digest)")
    if summary.get("run_profile") != run.get("profile"):
        raise corpus.CorpusError("os vereditos são de outra rodada (perfil de matching)")
    parsed = out.parse_output_profile(load(profile, "perfil de saída"))
    metadata = None if capture is None else out.parse_capture(load(capture, "metadados de captura"))
    return manifest, run, parsed, metadata


def _accepted(files: Source, pair_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The candidate and its verdict, bound together."""
    candidate = load(files.candidate, "candidato")
    document = load(files.verdict, "veredito")
    verdict = sgv.parse_verdict(document, candidate.get("status") == "estimated")
    if verdict.candidate_sha256 != sgv.digest(candidate) or verdict.candidate_id != pair_id:
        raise corpus.CorpusError("o veredito é de outro candidato")
    return candidate, document


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _lineage(
    manifest: Manifest, run: Mapping[str, Any], files: Source, pair_id: str
) -> dict[str, Any]:
    """The lineage of a render (EPIC-044 Lote 3): the photo as a corpus asset, the
    candidate and the verdict as members of the georeference artifact set, and the SGV
    profile that accepted the photo."""
    pair = next(p for p in manifest.pairs if p.pair_id == pair_id)
    asset = next(a for a in manifest.assets if a.asset_id == pair.target_asset_id)
    window = run["window_source"]
    georef = f"georef-{window}-{pair_id}"
    verdict = load(files.verdict, "veredito")
    inputs = [
        {
            "role": "target",
            "name": Path(asset.path).name,
            "sha256": asset.sha256,
            "origin": {"kind": "asset", "id": asset.asset_id},
        }
    ]
    for role, path in (("candidate", files.candidate), ("verdict", files.verdict)):
        inputs.append(
            {
                "role": role,
                "name": f"{path.parent.name}/{path.name}",
                "sha256": _sha(path),
                "origin": {"kind": "artifact_set", "id": georef},
            }
        )
    inputs += [dict(e) for e in files.extra]  # EPIC-053: the graph and the seed
    sgv_profile = verdict["profile"]
    return {
        "artifact_set": f"render-{window}-{pair_id}",
        "project": manifest.corpus_id,
        "retention": "project",
        "inputs": inputs,
        "policies": [
            {
                "kind": "sgv_profile",
                "id": sgv_profile["profile_id"],
                "version": sgv_profile["profile_version"],
                "sha256": sgv_profile["sha256"],
            }
        ],
        "verdict": {
            "verdict": verdict["verdict"],
            "failure_class": verdict["failure_class"],
            "evidence_sha256": verdict["evidence_digest"],
        },
    }


def _render_all(
    manifest: Manifest,
    run: Mapping[str, Any],
    folders: tuple[Path, Path],
    settings: tuple[
        out.OutputProfile, out.CaptureMetadata | None, Path, LocalCorpusFiles, ProductChooser | None
    ],
    graph: GraphSources | None = None,
) -> tuple[dict[str, Any], dict[str, str], list[str]]:
    profile, capture, target, files, chooser = settings
    assets = {a.asset_id: a for a in manifest.assets}
    pairs = {p.pair_id: p for p in manifest.pairs}
    rendered, skipped, apart = {}, {}, []
    for row in told("arquivos", run["chosen"]):
        pair_id = str(row["pair_id"])
        try:
            if "problem" in row:
                raise corpus.CorpusError(f"a rodada não estimou este par: {row['problem']}")
            found = own(folders, pair_id) if graph is None else graph.source(pair_id)
            if isinstance(found, str):
                skipped[pair_id] = found
                continue
            candidate, verdict = _accepted(found, pair_id)
            pose = found.pose or (folders[0], pair_id)
            product, reason = _product(
                verdict["verdict"], found.approved, chooser, pose, bool(run.get("flat"))
            )
            if reason is not None:
                skipped[pair_id] = reason
                continue
            photo = files.locate(assets[pairs[pair_id].target_asset_id].path)
            lineage = _lineage(manifest, run, found, pair_id)
            stem = PurePosixPath(assets[pairs[pair_id].target_asset_id].path).stem
            made = render_photo(
                photo, candidate, profile, capture, target, lineage,
                (verdict, f"corpus:{manifest.corpus_id}"), product, Names(stem),
            )  # fmt: skip
            rendered[pair_id] = {**made, "stem": stem}
        except OutsideRoot:
            raise
        except (ValueError, OSError, KeyError) as error:  # GeoreferencingError, CorpusError...
            apart.append(f"{pair_id}: {error}")
    return rendered, skipped, apart


def _product(
    verdict: str, approved: bool, chooser: ProductChooser | None, pose: Any, flat: bool = False
) -> tuple[Any, str | None]:
    """(the product, or why the photo is not rendered). An accepted (or approved) photo gets
    the rule's product; a reviewable one is rendered only as an orthophoto, when the
    project's ortho profile lets it through (ADR-062 D22); the rest are not rendered."""
    if verdict == "accepted" or approved:
        return (None if chooser is None else chooser.choose(*pose)), None
    reason = f"veredito {verdict}: só foto aceita pelo SGV vira COG"
    if verdict != "reviewable" or chooser is None or not chooser.project.ortho.accept_reviewable:
        return None, reason
    product = chooser.choose(pose[0], pose[1], None, False, True)
    if flat and product.reason == "relief_below_threshold" and chooser.plausible(*pose):
        return product, None
    if product.product != "orthophoto":
        return None, f"veredito reviewable sem ortofoto ({product.reason})"
    return product, None


def _chosen(run: Mapping[str, Any], wanted: Iterable[str]) -> list[Mapping[str, Any]]:
    """The positive pairs of the run, or exactly the ones named by --pair."""
    rows = [r for r in run.get("pairs", []) if isinstance(r, Mapping)]
    chosen = set(wanted)
    if not chosen:
        return [r for r in rows if r.get("kind") == "positive"]
    if unknown := sorted(chosen - {str(r.get("pair_id")) for r in rows}):
        raise corpus.CorpusError(f"par fora da rodada: {', '.join(unknown)}")
    return [r for r in rows if r.get("pair_id") in chosen]


def render_file(
    manifest_path: Path,
    folders: tuple[Path, Path],
    profile_path: Path,
    target: Path,
    options: Mapping[str, Any],
) -> tuple[dict[str, Any], int]:
    """`options`: root, env, capture (path or None), pairs (ids, empty for all), project
    (path or None: the georef project of `ops project-setup`, EPIC-111 Lote 4), graph
    (path or None: the folder of `ops reference-graph`, EPIC-053 Lote 3), flat (see above)."""
    try:
        manifest, run, profile, capture = _inputs(
            manifest_path, folders, profile_path, options.get("capture")
        )
        base = corpus_root(manifest, options.get("root"), options.get("env", {}))
        if base is None:
            raise corpus.CorpusError(
                f"raiz do corpus indisponível: use --root ou {manifest.root_env}"
            )
        rows = _chosen(run, options.get("pairs") or ())
        project = options.get("project")
        chooser = None if project is None else ProductChooser(Path(project))
        graph = sources_of(options, folders)
        target.mkdir(parents=True, exist_ok=True)
        settings = (profile, capture, target, LocalCorpusFiles(base), chooser)
        chosen = {**run, "chosen": rows, "flat": bool(options.get("flat"))}
        rendered, skipped, apart = _render_all(manifest, chosen, folders, settings, graph)
    except OutsideRoot as error:
        return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE
    except (homography.GeoreferencingError, corpus.CorpusError, ValueError, OSError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    report = _summary(profile.reference(), rendered, skipped, apart)
    if graph is not None:  # EPIC-053: which photos came through the graph
        report["graph"] = graph.summary(rendered)
    (target / "render.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report, OK if not apart else PROBLEMS


def _summary(reference: Any, rendered: dict[str, Any], skipped: Any, apart: Any) -> dict[str, Any]:
    """The run's render.json; `provenance_files` names each pair's provenance file, which
    carries the photo's original name (georef-results --renders reads it)."""
    return {
        "ok": not apart,
        "profile": reference,
        "rendered": {k: [o["file"]["name"] for o in v["outputs"]] for k, v in rendered.items()},
        "provenance": {k: v["provenance_sha256"] for k, v in rendered.items()},
        "provenance_files": {
            k: Names(v["stem"]).file("provenance.json") for k, v in rendered.items()
        },
        "products": {
            k: {"product": v["product"]["product"], "reason": v["product"]["reason"]}
            for k, v in rendered.items()
        },
        "warnings": {k: v["warnings"] for k, v in rendered.items() if v["warnings"]},
        "not_rendered": skipped,
        "problems": apart,
    }
