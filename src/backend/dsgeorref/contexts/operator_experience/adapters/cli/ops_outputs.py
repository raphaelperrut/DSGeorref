"""`dsgeorref ops` commands about outputs: the per-image results of a run (EPIC-030 Lote
3, pure BC-012), the output grids and COG validation of BC-006 (EPIC-044) and the
analysis mask of a photo (EPIC-045): `mask-build` (Lote 1), and `mask-preview MASK --photo
FILE --out FILE.png [--max-px N]` and `mask-correct MASK --correction FILE (--out DIR |
--target ASSET)` (Lote 3): with --target, MASK is a georef-masks folder and the target's
row of masks.json points to the new version; and the ArtifactSet of BC-013 (EPIC-046):
`artifactset-verify FOLDER` (Lote 1), `artifactset-publish SOURCE --request FILE --root DIR`
and `artifactset-recover ROOT` (Lote 2); and the marginal metadata of BC-006 (EPIC-048):
`metadata-regions PHOTO --mask DIR --out DIR` (Lote 1), `metadata-extract REGIONS --out
FILE` and `metadata-review METADATA --review FILE --out FILE` (Lote 2), `metadata-capture
METADATA --out FILE [--scan-dpi N]` (Lote 3); and the ModelPacks of BC-009 (EPIC-050):
`modelpack-verify MANIFEST --dir FOLDER --registry FILE` (Lote 1) and `modelpack-probe` (the
same, plus `--keypoints N --threads N`; Lote 2), and `georef-escalate` (Lote 3: the AI matcher
over the pairs a classic run failed or the SGV rejected)."""

import json
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import IO, Any

from .language import Messages

OUTPUT = "dsgeorref_geo.contexts.georeferencing.adapters.output.commands"
MASKING = "dsgeorref_geo.contexts.georeferencing.adapters.masking.commands"
CORPUS_MASKS = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.correcting"
MARGINAL = "dsgeorref_geo.contexts.georeferencing.adapters.marginal.commands"
MODELPACKS = "dsgeorref_ai.contexts.ai_recovery.adapters.modelpacks.commands"
PROBE = "dsgeorref_ai.contexts.ai_recovery.adapters.modelpacks.probing"
ESCALATE = "dsgeorref_ai.contexts.ai_recovery.adapters.escalation.commands"
ESTIMATION = "dsgeorref_geo.contexts.georeferencing.adapters.vision.estimation_probe"
SWEEP = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.sweeping"
SWEEP_AI = "dsgeorref_ai.contexts.ai_recovery.adapters.escalation.sweeping"
FAMILIES = ("mask-", "artifactset-", "metadata-", "modelpack-", "georef-es", "estimation-")


def _path(value: str | None) -> Path | None:
    return None if value is None else Path(value)


def results(args: Any, env: Mapping[str, str], out: IO[str] | None) -> int:
    """`ops georef-results` (EPIC-030 Lote 3): pure BC-012 code, no geo stack needed."""
    from dsgeorref.contexts.result_reporting.adapters.results.command import results_file

    folders = (Path(args.candidates), Path(args.verdicts), Path(args.provenance))
    places = (Path(args.out), _path(args.root))
    report, code = results_file(
        Path(args.manifest), folders, places[0], places[1], env, _path(args.renders)
    )
    print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
    return code


def _masks(module: Any, action: str, args: Any) -> tuple[Any, int]:
    if action == "mask-build":
        found = module.mask_build_file(
            Path(args.photo), Path(args.mask_profile), Path(args.out), args.sha256
        )
    elif action == "mask-preview":
        found = module.mask_preview_file(
            Path(args.mask), Path(args.photo), Path(args.out), args.max_px
        )
    elif (args.out is None) == (args.target is None):
        found = {"ok": False, "problems": ["use --out ou --target, um dos dois"]}, 1
    elif args.target is not None:
        found = module.correct_target_file(Path(args.mask), args.target, Path(args.correction))
    else:
        found = module.mask_correct_file(Path(args.mask), Path(args.correction), Path(args.out))
    return found[0], int(found[1])


def _metadata(module: Any, action: str, args: Any) -> tuple[Any, int]:
    if action == "metadata-regions":
        found = module.metadata_regions_file(Path(args.photo), Path(args.mask), Path(args.out))
    elif action == "metadata-extract":
        found = module.metadata_extract_file(
            Path(args.regions), Path(args.out), args.engine, args.languages
        )
    elif action == "metadata-capture":
        found = module.metadata_capture_file(Path(args.metadata), Path(args.out), args.scan_dpi)
    else:
        found = module.metadata_review_file(Path(args.metadata), Path(args.review), Path(args.out))
    return found[0], int(found[1])


def _sweep(module: Any, args: Any, env: Mapping[str, str]) -> tuple[Any, int]:
    """`ops georef-estimation-sweep` (EPIC-051 Lote 3): the classic matcher by default; with
    --modelpack, BC-009 builds the AI run (and the geo sweep runs over it)."""
    options = {"grid": args.grid, "pairs": args.pair or ()}
    options |= {"search": _path(args.search), "masks": _path(args.masks)}
    where = (Path(args.manifest), Path(args.profile), Path(args.out))
    if args.modelpack is None:
        found = module.sweep_file(*where, _path(args.root), env, options)
        return found[0], int(found[1])
    if args.pack_dir is None or args.registry is None:
        return {"ok": False, "problems": ["--modelpack exige --pack-dir e --registry"]}, 1
    options |= {"keypoints": args.keypoints, "threads": args.threads}
    pack = (Path(args.modelpack), Path(args.pack_dir), Path(args.registry))
    found = import_module(SWEEP_AI).ai_sweep_file(
        where[0], where[1:], pack, _path(args.root), env, options
    )
    return found[0], int(found[1])


def _modelpacks(module: Any, action: str, args: Any, env: Mapping[str, str]) -> tuple[Any, int]:
    """`ops modelpack-verify`, `modelpack-probe` and `georef-escalate` (EPIC-050), BC-009;
    and `ops estimation-probe` (EPIC-051 Lote 2), BC-006: the other probe of a runtime."""
    if action == "estimation-probe":
        found = module.estimation_probe_file(_path(args.golden), _path(args.record))
        return found[0], int(found[1])
    if action == "georef-estimation-sweep":
        return _sweep(module, args, env)
    if action == "georef-escalate":
        sources = (Path(args.classic), Path(args.verdicts), Path(args.profile), Path(args.out))
        pack = (Path(args.modelpack), Path(args.pack_dir), Path(args.registry))
        options = {"max_pairs": args.max_pairs, "keypoints": args.keypoints}
        options |= {"threads": args.threads, "search": _path(args.search)}
        options["masks"] = _path(args.masks)
        found = module.escalate_file(
            Path(args.manifest), sources, pack, _path(args.root), env, options
        )
        return found[0], int(found[1])
    where = (Path(args.manifest), Path(args.dir), Path(args.registry))
    if action == "modelpack-verify":
        found = module.modelpack_verify_file(*where)
    else:
        found = module.modelpack_probe_file(*where, args.keypoints, args.threads)
    return found[0], int(found[1])


def artifactset(action: str, args: Any, out: IO[str] | None) -> int:
    """`ops artifactset-verify`, `-publish` and `-recover` (EPIC-046): BC-013 code; the geo
    stack, when this instance has it, lends its readers (without it, geo checks fail)."""
    from dsgeorref.contexts.artifact_provenance.adapters.artifactset import commands
    from dsgeorref.contexts.artifact_provenance.adapters.artifactset.ports import load_ports

    ports = load_ports()
    if action == "artifactset-verify":
        report, code = commands.artifactset_verify_file(Path(args.folder), ports.describe)
    elif action == "artifactset-publish":
        report, code = commands.artifactset_publish_file(
            Path(args.source), Path(args.request), Path(args.root), ports
        )
    else:
        report, code = commands.artifactset_recover_file(Path(args.root), ports)
    print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
    return int(code)


def output(
    action: str,
    args: Any,
    out: IO[str] | None,
    err: IO[str],
    m: Messages,
    env: Mapping[str, str] | None = None,
) -> int:
    """`ops output-grid` and `ops cog-validate` (EPIC-044 Lotes 1 and 2), BC-006."""
    if action.startswith("artifactset-"):
        return artifactset(action, args, out)
    corpus = action == "mask-correct" and args.target is not None
    try:
        name = CORPUS_MASKS if corpus else MASKING if action.startswith("mask-") else OUTPUT
        ai = {"modelpack-verify": MODELPACKS, "modelpack-probe": PROBE, "georef-escalate": ESCALATE}
        ai |= {"estimation-probe": ESTIMATION, "georef-estimation-sweep": SWEEP}
        name = ai.get(action, name)
        module = import_module(MARGINAL if action.startswith("metadata-") else name)
    except ImportError:  # the geo package is not on this instance's path
        print(m("error.corpus_unavailable"), file=err)
        return 1
    if action.startswith(("modelpack-", "georef-es", "estimation-")):
        report, code = _modelpacks(module, action, args, env or {})
    elif action.startswith("mask-"):
        report, code = _masks(module, action, args)
    elif action.startswith("metadata-"):
        report, code = _metadata(module, action, args)
    elif action == "output-grid":
        report, code = module.output_grid_file(
            Path(args.candidate), Path(args.output_profile), _path(args.capture)
        )
    else:
        report, code = module.cog_validate_file(
            Path(args.file),
            Path(args.output_profile),
            _path(args.grid),
            args.kind,
            _path(args.validity),
        )
    print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
    return int(code)
