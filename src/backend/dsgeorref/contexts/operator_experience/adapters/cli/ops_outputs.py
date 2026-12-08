"""`dsgeorref ops` commands about outputs: the per-image results of a run (EPIC-030 Lote
3, pure BC-012) and the output grids and COG validation of BC-006 (EPIC-044)."""

import json
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import IO, Any

from .language import Messages

OUTPUT = "dsgeorref_geo.contexts.georeferencing.adapters.output.commands"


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


def output(action: str, args: Any, out: IO[str] | None, err: IO[str], m: Messages) -> int:
    """`ops output-grid` and `ops cog-validate` (EPIC-044 Lotes 1 and 2), BC-006."""
    try:
        module = import_module(OUTPUT)
    except ImportError:  # the geo package is not on this instance's path
        print(m("error.corpus_unavailable"), file=err)
        return 1
    if action == "output-grid":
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
