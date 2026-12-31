"""The matcher of a recorded run, built again (EPIC-049 Lote 2, ADR-090 D5): the same pack, by its
SHA-256, with the settings the run had. The classic pipeline needs none."""

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.running import ExternalRun

from ...domain import RunnerSettings, parse_manifest
from ..modelpacks.loading import LoadedMatcher, PackRefused, load_matcher

INFRA = Path(__file__).resolve().parents[7] / "infra/ai"
REGISTRY = INFRA / "matcher-registry.json"


def _loaded(
    model: Mapping[str, Any], folders: Sequence[Path], settings: RunnerSettings
) -> LoadedMatcher:
    manifest = INFRA / f"model-packs/{model['name']}-{model['version']}.json"
    if not manifest.is_file():
        raise ValueError(
            f"esta versão do sistema não conhece a IA {model['name']} {model['version']}"
        )
    pack = parse_manifest(json.loads(manifest.read_text(encoding="utf-8")))
    if pack.sha256 != model["sha256"]:
        raise ValueError(f"a IA {model['name']} deste programa não é a que casou a foto")
    refused = f"{model['name']} não está nas pastas informadas (--pack-dir)"
    for folder in folders:
        for place in (
            folder,
            folder / f"{model['name']}-{model['version']}",
            folder / model["name"],
        ):
            try:
                return load_matcher(manifest, place, REGISTRY, settings)
            except (PackRefused, OSError):  # not that one: the next
                continue
    raise ValueError(refused)


def matcher_of(folders: Sequence[Path]) -> Callable[[Mapping[str, Any]], ExternalRun | None]:
    """From the runner of a run.json to the matcher that does it again; each pack is read once."""
    known: dict[tuple[str, int, int], ExternalRun] = {}

    def build(runner: Mapping[str, Any]) -> ExternalRun | None:
        if runner["kind"] == "classic":
            return None
        params = next(s["params"] for s in runner["preprocessing"] if s["step"] == "matcher")
        settings = RunnerSettings(int(params["max_keypoints"]), int(params["threads"]))
        key = (str(runner["model"]["sha256"]), settings.max_keypoints, settings.threads)
        if key not in known:
            made = _loaded(runner["model"], folders, settings)
            told = {"max_keypoints": settings.max_keypoints, "threads": settings.threads}
            known[key] = ExternalRun(made.runner, made.use, made.license, told)
        return known[key]

    return build
