"""The cascade of reference sources (EPIC-059 Lote 6c, ADR-068 D16, D17).

D16: the photos the lot left without a result are looked for against the CBERS-4A, then the
Landsat TM, then the SPOT, then the Landsat MSS; each round only with the photos the round
before did not resolve, every source it tried for a photo excluded from the next. A photo the
SGV accepted is never redone; one no chosen scene covered has nothing left to try.

D17: of a photo's attempts, the one that counts has the best SGV verdict (accepted before
reviewable; rejected and the rest never count), then the smallest transfer error (median),
then the earlier round. The ground truth never chooses: it only evaluates.

The document `reference-cascade` 1.0.0 records every round and every attempt; its reader
chooses again and refuses one whose choice differs (fail-closed).
"""

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .errors import SceneError

CASCADE_VERSION = "1.0.0"
RANK = {"accepted": 0, "reviewable": 1}
VERDICTS = frozenset({"accepted", "reviewable", "rejected"})
SHA = re.compile(r"^[0-9a-f]{64}$")
DROPPED = {
    "accepted": "aceita pelo SGV: não é refeita (D16)",
    "nothing": "nenhuma cena escolhida a cobriu nesta rodada: nada mais a tentar",
}


@dataclass(frozen=True)
class Attempt:
    """A photo against one alternative reference, in one round, as the SGV judged it."""

    round: int
    source_id: str
    pair_id: str
    verdict: str
    transfer_error_p50_m: float | None

    def document(self) -> dict[str, Any]:
        p50 = self.transfer_error_p50_m
        return {"round": self.round, "source_id": self.source_id, "pair_id": self.pair_id,
                "verdict": self.verdict,
                "transfer_error_p50_m": None if p50 is None else round(p50, 3)}  # fmt: skip


def choose(attempts: Iterable[Attempt]) -> Attempt | None:
    """D17: the attempt that counts for a photo, or None when none is usable."""
    usable = [a for a in attempts if a.verdict in RANK]
    if not usable:
        return None
    return min(usable, key=lambda a: (RANK[a.verdict], _p50(a), a.round))


def _p50(attempt: Attempt) -> float:
    found = attempt.transfer_error_p50_m
    return math.inf if found is None else found


def next_photos(
    photos: Sequence[Mapping[str, Any]], tried: Mapping[str, Iterable[str]], accepted: set[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """D16: (the photos of the next round's request, the ones dropped with the reason)."""
    kept, dropped = [], []
    for photo in photos:
        image, sources = photo["photo_id"], sorted(set(tried.get(photo["photo_id"], ())))
        if image in accepted or not sources:
            reason = DROPPED["accepted" if image in accepted else "nothing"]
            dropped.append({"photo_id": image, "reason": reason})
            continue
        excluded = sorted(set(photo["exclude_sources"]) | set(sources))
        kept.append({**photo, "exclude_sources": excluded})
    return kept, dropped


def _chosen(found: Attempt | None) -> dict[str, Any] | None:
    if found is None:
        return None
    return {"round": found.round, "pair_id": found.pair_id, "source_id": found.source_id,
            "verdict": found.verdict}  # fmt: skip


def _summary(photos: list[dict[str, Any]]) -> dict[str, Any]:
    chosen = [p["chosen"] for p in photos if p["chosen"] is not None]
    by_source: dict[str, int] = {}
    for found in chosen:
        by_source[found["source_id"]] = by_source.get(found["source_id"], 0) + 1
    return {
        "photos": len(photos),
        "accepted": sum(1 for c in chosen if c["verdict"] == "accepted"),
        "reviewable": sum(1 for c in chosen if c["verdict"] == "reviewable"),
        "without_result": len(photos) - len(chosen),
        "by_source": dict(sorted(by_source.items())),
    }


def cascade_document(
    lot_id: str, rounds: Sequence[Mapping[str, Any]], attempts: Mapping[str, list[Attempt]]
) -> dict[str, Any]:
    """`rounds`: {round, manifest_sha256, sgv_profile} in order; `attempts` by photo."""
    photos = []
    for image in sorted(attempts):
        tried = sorted(attempts[image], key=lambda a: (a.round, a.pair_id))
        photos.append({"photo_id": image, "attempts": [a.document() for a in tried],
                       "chosen": _chosen(choose(tried))})  # fmt: skip
    return {"schema_version": CASCADE_VERSION, "lot_id": lot_id, "rounds": list(rounds),
            "photos": photos, "summary": _summary(photos)}  # fmt: skip


def _attempt(raw: Any, rounds: set[int], where: str) -> Attempt:
    keys = {"round", "source_id", "pair_id", "verdict", "transfer_error_p50_m"}
    if not isinstance(raw, Mapping) or set(raw) != keys:
        raise SceneError(f"{where}: campos devem ser {', '.join(sorted(keys))}")
    p50 = raw["transfer_error_p50_m"]
    if raw["round"] not in rounds or raw["verdict"] not in VERDICTS:
        raise SceneError(f"{where}: rodada ou veredito desconhecido")
    if p50 is not None and (not isinstance(p50, int | float) or p50 < 0):
        raise SceneError(f"{where}: transfer_error_p50_m inválido")
    return Attempt(int(raw["round"]), str(raw["source_id"]), str(raw["pair_id"]),
                   str(raw["verdict"]), None if p50 is None else float(p50))  # fmt: skip


def _rounds(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise SceneError("cascata: rounds vazia")
    for index, entry in enumerate(raw, start=1):
        keys = {"round", "manifest_sha256", "sgv_profile"}
        if not isinstance(entry, Mapping) or set(entry) != keys or entry["round"] != index:
            raise SceneError(f"cascata: rodada {index} com campos ou número errados")
        if entry["manifest_sha256"] is not None and not SHA.match(str(entry["manifest_sha256"])):
            raise SceneError(f"cascata: rodada {index} com manifest_sha256 inválido")
    return [dict(r) for r in raw]


def parse_cascade(raw: Any) -> dict[str, Any]:
    """A `reference-cascade` 1.0.0 document, chosen again (fail-closed)."""
    keys = {"schema_version", "lot_id", "rounds", "photos", "summary"}
    if not isinstance(raw, Mapping) or set(raw) != keys:
        raise SceneError(f"cascata: campos devem ser {', '.join(sorted(keys))}")
    if raw["schema_version"] != CASCADE_VERSION or not isinstance(raw["photos"], list):
        raise SceneError(f"cascata: versão {CASCADE_VERSION} esperada")
    rounds = _rounds(raw["rounds"])
    numbers = {r["round"] for r in rounds}
    attempts: dict[str, list[Attempt]] = {}
    for photo in raw["photos"]:
        where = f"cascata: foto {photo.get('photo_id') if isinstance(photo, Mapping) else '?'}"
        if not isinstance(photo, Mapping) or not isinstance(photo.get("attempts"), list):
            raise SceneError(f"{where}: sem tentativas")
        attempts[str(photo["photo_id"])] = [_attempt(a, numbers, where) for a in photo["attempts"]]
    again = cascade_document(str(raw["lot_id"]), rounds, attempts)
    if again != dict(raw):
        raise SceneError("cascata: a escolha gravada difere da refeita (D17)")
    return again
