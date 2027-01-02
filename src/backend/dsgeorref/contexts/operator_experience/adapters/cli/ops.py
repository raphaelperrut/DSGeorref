"""`dsgeorref ops`: the instance processes under the one executable (EPIC-020 decision 8).

Each command delegates to the entry point that already runs it, so nothing is duplicated:
the BC-010 supervision loop, worker, direct runner, readiness and reconcile, and the BC-014
hardware preflight. They read the instance configuration, need no token and keep the exit
codes of the command they start.

`ops replay FILE [--profile FILE] [--public-key FILE]` (EPIC-104 Lotes 3 and 4) checks the
bundle's SHA-256 (and, with --public-key, its Ed25519 signature, ADR-061), replays the
recorded scheduler decisions offline and prints the scheduler-replay/1 report (exit 0
equivalent, 3 diverges, 1 unusable); it needs neither configuration nor database.

`ops corpus-verify MANIFEST [--root DIR]` and `ops corpus-report MANIFEST` (EPIC-021 Lote 2)
check a scientific corpus against its files and print its stratification report; exit 0
ok, 3 problems, 1 unusable input. `ops corpus-gate MANIFEST --result FILE ... --profile FILE
--sentinels FILE [--baseline FILE]` (Lote 4; gate 2.0 in EPIC-028 Lote 3) runs the
promotion gate: exit 0 PROMOTE, 3 REJECT, 1 unusable input.
`ops corpus-baseline MANIFEST --sentinels FILE --result FILE ... --id ID --version X.Y.Z
--created DATE --out DIR` (EPIC-028 Lote 2) writes a layered, immutable baseline once:
exit 0 written, 3 the version already exists, 1 unusable input. They run the BC-007
corpus tools of the geo package.

`ops georef-run MANIFEST --profile FILE --out DIR [--root DIR] [--pair ID ...]` (EPIC-023
Lote 4) runs the BC-006 classical pipeline over the corpus pairs and writes one homography
candidate per pair; exit 0 every pair ran, 3 some pair could not, 1 unusable input.
`ops georef-evaluate MANIFEST --candidates DIR [--root DIR]` (Lote 5) measures those
candidates on the corpus ground truth; exit 0 complete, 3 some pair unusable, 1 unusable.
`ops georef-search MANIFEST --profile FILE --out DIR --sheet SYSTEM:CODE [--root DIR]
[--pair ID ...]` (EPIC-022 Lote 3) ranks reference windows per target; `georef-run
--search DIR` then uses them; exit 0 every target got a result, 3 some file, 1 unusable.
`ops georef-search-evaluate MANIFEST --search DIR [--root DIR]` (Lote 4) measures the
search on the ground truth; exit 0 complete, 3 some target unusable, 1 unusable.
`ops georef-verify MANIFEST --candidates DIR --sgv-profile FILE --out DIR [--root DIR]`
(EPIC-024 Lote 4) runs the Strong Geometric Verifier over a georef-run folder; exit 0
every pair has a verdict, 3 some pair could not be verified, 1 unusable input.
`georef-evaluate --verdicts DIR [--result FILE --split NAME]` adds the verdicts and
writes the benchmark-result ops corpus-gate reads; `--project FILE [--poses DIR]` (EPIC-111
Lote 5) adds the camera's error and the product the rule chooses.
`ops quality-profile-init|register|retire|list|show REGISTRY ...` (EPIC-025 Lote 2) keeps
a QualityProfile registry: a hash-chained log and one immutable document per version;
`ops quality-profile-clone CUSTOM --official OFFICIAL --from ID@VERSION --id NEW_ID ...`
(Lote 3) registers an audited clone that only tightens its parent;
`ops sgv-calibrate MANIFEST --candidates DIR --verdicts DIR ... --sgv-profile FILE
--tolerance M --out FILE` (Lote 4) writes the calibration report of the development split,
and `ops quality-profile-promote OFFICIAL ID@VERSION --report FILE --decision FILE` makes a
calibrated candidate official with that report and a PROMOTE of the corpus gate;
`ops provenance-check DIR [--assets FILE]` (EPIC-026 Lote 2) checks the lineage across the
provenance documents of a folder; exit 0 consistent, 3 broken, 1 unusable;
`ops georef-provenance MANIFEST --candidates DIR --verdicts DIR --out DIR` (Lote 3) writes
one provenance document per pair of a run and checks their lineage at once;
`ops plan-eligibility CONTEXT --catalog DIR` (EPIC-029 Lote 2) runs the BC-004
eligibility planner over the stage and capability catalogs of a folder; exit 0 every plan
stage has an eligible capability, 3 some stage is blocked, 1 unusable;
`ops plan-create REQUEST --catalog DIR` (Lote 3) plans a ProcessingPlan 2.0.0, exit 0
planned, 3 blocked, 1 unusable; `ops plan-show PLAN --catalog DIR` checks a plan and prints
it with its execution snapshot, exit 0 sound, 1 unusable; `ops plan-variant` (EPIC-065) in
`ops_plans`;
`ops server-*` (EPIC-113) in `ops_server`;
`ops source-*` (EPIC-027/058) in `ops_sources`; camera-, project-, reference- and provisional-
(EPIC-111/053/054) in `ops_ortho`;
`ops georef-results MANIFEST --candidates DIR --verdicts DIR --provenance DIR --out DIR
[--root DIR]` (EPIC-030 Lote 3) exports one result per image of a run (results.json and
results.csv); exit 0 written, 3 written with some image apart, 1 unusable;
`ops output-grid CANDIDATE --output-profile FILE [--capture FILE]` (EPIC-044 Lote 1)
prints the output grids of an estimated homography, in the reference CRS and in EPSG:4674,
with the native resolution; exit 0 the grid, 3 refused, 1 unusable;
`ops georef-render MANIFEST --candidates DIR --verdicts DIR --output-profile FILE --out DIR
[--root DIR] [--capture FILE] [--pair ID ...] [--project FILE] [--graph DIR]` renders the
COGs of every accepted photo (--project: EPIC-111 orthophoto; --graph: EPIC-053 recovered
photos), exit 0 all rendered, 3 some photo apart, 1 unusable; `ops cog-validate
FILE --output-profile FILE [--grid FILE --kind K] [--validity FILE]` validates a COG
independently, exit 0 valid, 3 invalid, 1 unusable;
`ops georef-render-demo MANIFEST --output-profile FILE --out DIR [--root DIR]
[--capture FILE] [--pair ID ...]` (Lote 3) renders photos with the homography of their
ground truth, a development demonstration never operational;
`ops georef-masks MANIFEST --mask-profile FILE --out DIR [--root DIR] [--pair ID ...]`
(EPIC-045 Lote 2) builds the analysis mask of every target, exit 0 all built or reused, 3
some target apart, 1 unusable; `ops georef-run --masks DIR` matches only on terrain;
exit 0 ok, 3 refused transition or registry with problems, 1 unusable input.
"""

import json
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import IO, Any

from .language import Messages
from .ops_ortho import ORTHO_CALLS, ORTHO_FAMILIES, ORTHO_MODULES
from .ops_outputs import FAMILIES, output, results
from .ops_plans import planning
from .ops_server import server
from .ops_sources import SOURCE_CALLS, SOURCE_MODULES

JOBS = "dsgeorref.contexts.job_orchestration.adapters.messaging.commands"
HARDWARE = "dsgeorref.contexts.operations_audit.adapters.hardware.cli"
REPLAY = "dsgeorref.contexts.job_orchestration.adapters.jobs.replaying"
CORPUS = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.commands"
PROFILES = "dsgeorref_geo.contexts.geometric_quality.adapters.profiles.commands"
CLONES = "dsgeorref_geo.contexts.geometric_quality.adapters.profiles.cloning"
PROMOTION = "dsgeorref_geo.contexts.geometric_quality.adapters.profiles.promoting"
CALIBRATION = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.calibrating"
COMMANDS: tuple[str, ...] = (
    *("supervise", "worker", "direct", "ready", "reconcile", "preflight", "replay"),
    *(
        "corpus-verify",
        "corpus-report",
        "corpus-gate",
        "corpus-baseline",
        "georef-run",
        "georef-evaluate",
        "georef-search",
        "georef-search-evaluate",
        *("georef-verify", "georef-provenance", "georef-results"),
        *("reference-next", "reference-cascade", "reference-plan", "gcps-export", "gcps-import"),
        *("output-grid", "georef-render", "cog-validate", "georef-render-demo"),
        *("mask-build", "mask-preview", "mask-correct", "modelpack-probe", "reference-prepare"),
        *("metadata-regions", "metadata-extract", "metadata-review", "metadata-capture"),
        *("artifactset-verify", "artifactset-publish", "artifactset-recover", "modelpack-verify"),
        *("georef-masks", "georef-escalate", "estimation-probe", "georef-estimation-sweep"),
    ),
    *(
        "quality-profile-init",
        "quality-profile-register",
        "quality-profile-retire",
        "quality-profile-list",
        "quality-profile-show",
        "quality-profile-clone",
        "quality-profile-promote",
        "sgv-calibrate",
        "provenance-check",
        *("source-fetch", "source-index", "source-elevation", "source-stac", "reference-request"),
        *("camera-fit", "project-setup", "reference-graph", "reference-graph-check"),
        *("reference-graph-sensitivity", "provisional-components", "lot-results", "lot-retry"),
        *("lot-manifest", "lot-readme", "lot-references", "lot-neighbours", "lot-look-again"),
        *("lot-preflight", "lot-inventory", "lot-clean", "lot-package", "lot-reproduce"),
        "lot-heat",
        *("lot-backdrop", "scene-store-adopt", "scene-store-free"),
        *("server-setup", "server-check", "server-run", "server-recover"),
        "server-import",
        *("provisional-components-preview", "provisional-components-correct", "reference-search"),
        *("provisional-components-evaluate", "plan-eligibility", "plan-create", "plan-show"),
        *("plan-variant", "relative-mosaic", "relative-mosaic-render", "reference-triage"),
        *("neighbour-check", "relative-mosaic-place", "relative-mosaic-groups"),
        *("relative-mosaic-verify", "relative-mosaic-locate", "neighbour-confirm"),
        *("relative-mosaic-anchors", "relative-mosaic-adjust", "relative-mosaic-read"),
        "relative-mosaic-anchor-edit",
        *("relative-mosaic-notes", "relative-mosaic-names", "relative-mosaic-anchor-plan"),
    ),
)


PROFILE_FAMILIES = ("quality-profile-", "source-", *ORTHO_FAMILIES)


def run(
    action: str,
    env: Mapping[str, str],
    err: IO[str],
    m: Messages,
    args: Any = None,
    out: IO[str] | None = None,
) -> int:
    if action == "replay":
        return replay(args, out, err, m)
    if action == "provenance-check":
        return provenance(args, out)
    if action == "georef-results":
        return results(args, env, out)
    if action in ("output-grid", "cog-validate") or action.startswith(FAMILIES):
        return output(action, args, out, err, m, env)
    if action.startswith("plan-"):
        return planning(action, args, out)
    if action.startswith("server-"):
        return server(action, args, env, err, m, out)
    if action.startswith(PROFILE_FAMILIES) or action == "sgv-calibrate":
        return profiles(action, args, out, err, m, env)
    if action.startswith(("corpus-", "georef-")):
        return corpus(action, args, env, out, err, m)
    try:
        if action == "preflight":
            return int(import_module(HARDWARE).main(env))
        return int(import_module(JOBS).main([action], env))
    except KeyError:
        # A required variable is missing; never echo the configuration itself.
        print(m("error.configuration"), file=err)
        return 1


def replay(args: Any, out: IO[str] | None, err: IO[str], m: Messages) -> int:
    module = import_module(REPLAY)
    profile = None if args.profile is None else Path(args.profile)
    public = None if args.public_key is None else Path(args.public_key)
    try:
        report, code = module.replay_file(Path(args.bundle), profile, public)
    except module.UnverifiedBundle:
        print(m("error.replay_signature"), file=err)
        return 1
    except ValueError:
        print(m("error.replay_input"), file=err)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
    return int(code)


def _path(value: str | None) -> Path | None:
    return None if value is None else Path(value)


def _result(args: Any) -> tuple[Path, str] | None:
    return None if args.result is None else (Path(args.result), str(args.split))


def _camera(args: Any) -> tuple[Path | None, ...]:  # georef-evaluate, EPIC-111 and 053
    return _path(args.project), _path(args.poses), _path(args.graph)


# Each corpus command: (geo module, parsed args, manifest, environment) -> (report, exit code).
_CORPUS_CALLS: dict[str, Any] = {
    "corpus-verify": lambda mod, a, man, env: mod.verify_file(man, _path(a.root), env),
    "corpus-report": lambda mod, a, man, env: mod.report_file(man),
    "corpus-gate": lambda mod, a, man, env: mod.gate_file(
        man,
        [Path(r) for r in a.result],
        Path(a.profile),
        Path(a.sentinels),
        _path(a.baseline),
    ),
    "corpus-baseline": lambda mod, a, man, env: mod.corpus_baseline_file(
        man,
        {
            "sentinels": a.sentinels,
            "results": a.result,
            "baseline_id": a.id,
            "baseline_version": a.version,
            "created": a.created,
            "out": a.out,
        },
    ),
    "georef-run": lambda mod, a, man, env: mod.georef_file(
        man,
        Path(a.profile),
        Path(a.out),
        _path(a.root),
        env,
        a.pair or (),
        _path(a.search),
        _path(a.masks),
    ),
    "georef-masks": lambda mod, a, man, env: mod.georef_masks_file(
        man, Path(a.mask_profile), Path(a.out), _path(a.root), env, a.pair or ()
    ),
    "georef-search": lambda mod, a, man, env: mod.georef_search_file(
        man, Path(a.profile), Path(a.out), a.sheet, _path(a.root), env, a.pair or ()
    ),
    "georef-evaluate": lambda mod, a, man, env: mod.georef_evaluate_file(
        man, Path(a.candidates), _path(a.root), env, _path(a.verdicts), _result(a), _camera(a)
    ),
    "georef-verify": lambda mod, a, man, env: mod.georef_verify_file(
        man, Path(a.candidates), Path(a.sgv_profile), Path(a.out), _path(a.root), env, a.masks
    ),
    "georef-provenance": lambda mod, a, man, env: mod.georef_provenance_file(
        man,
        (Path(a.candidates), Path(a.verdicts)),
        Path(a.out),
        {"project": a.project, "retention": a.retention},
    ),
    "georef-render": lambda mod, a, man, env: mod.georef_render_file(
        man,
        (Path(a.candidates), Path(a.verdicts)),
        Path(a.output_profile),
        Path(a.out),
        {"root": _path(a.root), "env": env, "capture": _path(a.capture), "pairs": a.pair or ()}
        | {"project": _path(a.project), "graph": _path(a.graph), "flat": a.flat_reviewable},
    ),
    "georef-render-demo": lambda mod, a, man, env: mod.georef_render_demo_file(
        man,
        Path(a.output_profile),
        Path(a.out),
        {"root": _path(a.root), "env": env, "capture": _path(a.capture), "pairs": a.pair or ()},
    ),
    "georef-search-evaluate": lambda mod, a, man, env: mod.georef_search_evaluate_file(
        man, Path(a.search), _path(a.root), env
    ),
}


def corpus(
    action: str, args: Any, env: Mapping[str, str], out: IO[str] | None, err: IO[str], m: Messages
) -> int:
    try:
        module = import_module(CORPUS)
    except ImportError:  # the geo package is not on this instance's path
        print(m("error.corpus_unavailable"), file=err)
        return 1
    report, code = _CORPUS_CALLS[action](module, args, Path(args.manifest), env)
    if action == "georef-provenance" and code == 0:
        report, code = _with_lineage(report)
    print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
    return int(code)


def _with_lineage(report: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """What georef-provenance wrote is checked at once by the BC-013 lineage check."""
    from dsgeorref.contexts.artifact_provenance.adapters.provenance.checking import check_folder

    lineage, code = check_folder(Path(report["folder"]), Path(report["assets"]))
    return {**report, "ok": lineage["ok"], "lineage_problems": lineage["problems"]}, code


# Each QualityProfile registry command: (geo module, parsed args) -> (report, exit code).
_PROFILE_CALLS: dict[str, Any] = {
    "quality-profile-init": lambda mod, a: mod.init_file(Path(a.registry), a.kind, a.id),
    "quality-profile-register": lambda mod, a: mod.register_file(
        Path(a.registry), Path(a.profile), a.by, a.reason, None, _path(a.official)
    ),
    "quality-profile-retire": lambda mod, a: mod.retire_file(
        Path(a.registry), a.ref, a.by, a.reason, None, _path(a.official)
    ),
    "quality-profile-list": lambda mod, a: mod.list_file(Path(a.registry), _path(a.official)),
    "quality-profile-show": lambda mod, a: mod.show_file(
        Path(a.registry), a.ref, _path(a.official)
    ),
    "quality-profile-clone": lambda mod, a: mod.clone_file(
        Path(a.registry), Path(a.official), a.source, a.id, _clone_options(a)
    ),
    "quality-profile-promote": lambda mod, a: mod.promote_file(
        Path(a.registry), a.ref, (Path(a.report), Path(a.decision)), a.by, a.reason
    ),
    **SOURCE_CALLS,
    **ORTHO_CALLS,
    "sgv-calibrate": lambda mod, a: mod.calibrate_file(
        Path(a.manifest), _runs(a), Path(a.sgv_profile), _calibration_options(a), a.env
    ),
}
_MODULES = {
    "quality-profile-clone": CLONES,
    "quality-profile-promote": PROMOTION,
    "sgv-calibrate": CALIBRATION,
    **SOURCE_MODULES,
    **ORTHO_MODULES,
}


def _runs(args: Any) -> list[tuple[Path, Path]]:
    if len(args.candidates) != len(args.verdicts):
        return []  # refused by the command: each --candidates needs its --verdicts
    return [(Path(c), Path(v)) for c, v in zip(args.candidates, args.verdicts, strict=True)]


def _calibration_options(args: Any) -> dict[str, Any]:
    return {
        "tolerance_m": args.tolerance,
        "budget": args.budget,
        "out": args.out,
        "root": _path(args.root),
    }


def _clone_options(args: Any) -> dict[str, Any]:
    return {
        "version": args.version,
        "sets": args.set or [],
        "min_inliers": args.min_inliers,
        "by": args.by,
        "reason": args.reason,
    }


def profiles(
    action: str,
    args: Any,
    out: IO[str] | None,
    err: IO[str],
    m: Messages,
    env: Mapping[str, str] | None = None,
) -> int:
    try:
        module = import_module(_MODULES.get(action, PROFILES))
    except ImportError:  # the geo package is not on this instance's path
        print(m("error.corpus_unavailable"), file=err)
        return 1
    args.env = dict(env or {})
    report, code = _PROFILE_CALLS[action](module, args)
    print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
    return int(code)


def provenance(args: Any, out: IO[str] | None) -> int:
    """`ops provenance-check DIR [--assets FILE]` (EPIC-026 Lote 2): pure BC-013 code, it
    runs on any instance, with or without the geo stack."""
    from dsgeorref.contexts.artifact_provenance.adapters.provenance.checking import check_folder

    report, code = check_folder(Path(args.folder), _path(args.assets))
    print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
    return code
