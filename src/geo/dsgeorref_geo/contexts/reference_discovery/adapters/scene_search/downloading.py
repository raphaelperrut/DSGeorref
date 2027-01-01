"""The files of a chosen catalogue scene, downloaded through the EPIC-058 gateway
(EPIC-059 Lote 5a; Owner's decision of 12/12/2026: download with progress, or a folder).

`SceneDownloads(catalogues, profile, policy, folder, options)` reaches each STAC source of
`scene-catalogues` by its provider configuration. `fetch(scene, names)` brings the files a
recipe needs (the scene's own asset and its sibling bands, next to it on the server) into
`folder`, by name, unless already there: each one an offer of the scene's provider and
class, so the gateway decides as for any download (policy, rights, budget, size, CRS,
audit) and shows its progress on stderr. A refusal is the scene's problem, not the run's.

With a store (storing.py, EPIC-061), a file another lot downloaded from the same address is
used in place of a download, as long as the gateway would still download it; it goes in
`reused`, never in `done`. What is downloaded is kept there. The scene was chosen before: the
store never changes which one.
"""

import json
import os
import sys
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from ...domain.scenes.catalogues import parse_catalogues
from ...domain.scenes.profile import parse_source_profile
from ...domain.sources import Budget, Offer, parse_policy, parse_stac_config
from ...domain.sources.stac import Twin
from ..sources.addresses import Paused, Refused
from ..sources.audit import AuditLog
from ..sources.gateway import Download, SourceGateway
from ..sources.pieces import Pace
from ..sources.progress import Progress
from ..sources.stac import StacProvider
from .storing import store_of

MAX_FILES = 1000
TURN_S = 600.0  # from the first address, before the faster one is asked again
TURNS = 24


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _progress(offer: Offer) -> Progress:
    return Progress(offer.asset_id, sys.stderr)


class SceneDownloads:
    def __init__(
        self,
        catalogues_path: Path,
        profile_raw: Any,
        policy_path: Path,
        folder: Path,
        options: Mapping[str, Any],
    ) -> None:
        catalogues = parse_catalogues(_read(catalogues_path), parse_source_profile(profile_raw))
        policy = parse_policy(_read(policy_path))
        self.configs = {
            source_id: parse_stac_config(_read(catalogues_path.parent / str(c.provider)))
            for source_id, c in catalogues.items()
            if c.kind == "stac"
        }
        self.folder, quarantine = folder, folder / ".quarentena"
        extras: dict[str, Any] = {k: v for k, v in options.items() if k == "resolver"}
        if options.get("audit"):
            extras["audit"] = AuditLog(Path(options["audit"]))
        providers = {
            c.capabilities.provider_id: StacProvider(c, policy, quarantine, **extras)
            for c in self.configs.values()
        }
        budget = Budget(MAX_FILES, policy.limits.max_bytes * MAX_FILES)
        self.gateway = SourceGateway(
            policy, providers.values(), quarantine, budget, progress=_progress, **extras
        )
        self.done: list[dict[str, Any]] = []
        self.reused: list[dict[str, Any]] = []
        self.store = store_of(os.environ)

    def _download(self, offer: Offer, twin: Twin | None) -> Download:
        """From the twin address, when there is one and the e-mail it asks for (the INPE's
        image catalogue, much faster). When it refuses, `TURN_S` from the first address, and
        the twin is asked once more: it gives each e-mail ten downloads per hour."""
        url = twin.url(offer.url, os.environ.get(twin.email_env)) if twin else None
        if url is None:
            return self.gateway.download(offer)
        fast = Pace(at_once=1, single=True, same_as=offer.url)
        for _ in range(TURNS):
            try:
                return self.gateway.download(replace(offer, url=url), fast)
            except Refused as refused:
                self._say(offer, f"o endereço mais rápido não serviu ({refused}); pelo outro, "
                                 f"e nova tentativa em {TURN_S / 60:.0f} min")  # fmt: skip
            try:
                return self.gateway.download(offer, Pace(for_s=TURN_S))
            except Paused:
                self._say(offer, "tentando de novo o endereço mais rápido")
        return self.gateway.download(offer)

    def _say(self, offer: Offer, text: str) -> None:
        print(f"{offer.asset_id}: {text}", file=sys.stderr, flush=True)

    def fetch(self, scene: Mapping[str, Any], names: list[str]) -> None:
        """The missing files of `names` (siblings of the scene's own), into the folder."""
        config = self.configs.get(scene["source_id"])
        if config is None:
            raise ValueError(f"fonte {scene['source_id']} sem catálogo STAC para baixar")
        folder_url = str(scene["url"]).rsplit("/", 1)[0]
        own = str(scene["url"]).rsplit("/", 1)[1]
        self.folder.mkdir(parents=True, exist_ok=True)
        for name in names:
            target = self.folder / name
            if target.is_file():
                continue
            offer = Offer(
                config.capabilities.provider_id,
                config.class_id,
                f"{scene['scene_id']}/{name}",
                f"{folder_url}/{name}",
                "image/tiff",
                scene["size_bytes"] if name == own else None,
            )
            if self._stored(offer, scene, target):
                continue
            got = self._download(offer, config.twin)
            os.replace(got.path, target)
            self.done.append({"scene_id": scene["scene_id"], "file": name,
                              "bytes": got.size, "sha256": got.sha256})  # fmt: skip
            if self.store is not None:
                about = {"url": offer.url, "file": name, "scene_id": scene["scene_id"],
                         "source_id": scene["source_id"], "provider_id": offer.provider_id,
                         "class_id": offer.class_id}  # fmt: skip
                self.store.keep(target, about, got.rights, (got.sha256, got.size))

    def _stored(self, offer: Offer, scene: Mapping[str, Any], target: Path) -> bool:
        if self.store is None or not self.gateway.availability(offer).downloadable:
            return False
        found = self.store.take(offer.url, target, offer.size_bytes)
        if found is not None:
            self.reused.append({"scene_id": scene["scene_id"], "file": target.name,
                                "bytes": found.size, "sha256": found.sha256})  # fmt: skip
        return found is not None
