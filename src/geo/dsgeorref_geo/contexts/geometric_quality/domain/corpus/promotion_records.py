"""What the promotion gate reads (EPIC-021 Lote 4, REQ-FS1-010, ADR-053).

A `BenchmarkResult` is one candidate's verdict on every pair of one split of one corpus,
bound to the corpus digest. A `PromotionProfile` holds the limits of each dimension of
the gate; the numbers live in the profile, never in code (ADR-053: quantitative
parameters belong to Benchmark Profiles). Both parse fail-closed.
"""

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .records import SPLITS, CorpusError

RESULT_SCHEMA_VERSION = "1.0.0"
PROFILE_SCHEMA_VERSION = "1.0.0"
VERDICTS = ("accepted", "rejected", "abstained")
CLASSES = ("easy", "hard")
HEX64 = re.compile(r"^[a-f0-9]{64}$")


@dataclass(frozen=True)
class Outcome:
    pair_id: str
    verdict: str
    rmse_m: float | None


@dataclass(frozen=True)
class BenchmarkResult:
    corpus_id: str
    corpus_digest: str
    candidate: tuple[str, str, str]  # name, version, sha256
    split: str
    outcomes: tuple[Outcome, ...]


@dataclass(frozen=True)
class PromotionProfile:
    profile_id: str
    profile_version: str
    deciding_split: str
    allow_contamination: bool
    false_accepts_max: int
    out_of_tolerance_accepts_max: int
    rmse_tolerance_m: float
    positive_accept_rate_min: float
    negative_classes_required: tuple[str, ...]


def _get(record: Any, key: str, kind: type | tuple[type, ...], where: str) -> Any:
    if not isinstance(record, Mapping) or key not in record:
        raise CorpusError(f"{where}: campo obrigatório ausente: {key}")
    value = record[key]
    if isinstance(value, bool) != (kind is bool) or not isinstance(value, kind):
        raise CorpusError(f"{where}: campo {key} com tipo inválido")
    return value


def _number(record: Any, key: str, where: str, low: float, high: float) -> float:
    value = float(_get(record, key, (int, float), where))
    if not math.isfinite(value) or not low <= value <= high:
        raise CorpusError(f"{where}: {key} fora do intervalo [{low}, {high}]")
    return value


def _count(record: Any, key: str, where: str, high: int | None) -> int:
    """A count limit; `high` 0 makes it a hard zero (no false accept is ever tolerated)."""
    value: int = _get(record, key, int, where)
    if value < 0 or (high is not None and value > high):
        raise CorpusError(f"{where}: {key} fora do intervalo permitido")
    return value


def _version(record: Any, expected: str, where: str) -> None:
    if _get(record, "schema_version", str, where) != expected:
        raise CorpusError(f"{where}: schema_version deve ser {expected}")


def _outcome(record: Any) -> Outcome:
    where = f"resultado do par {record.get('pair_id') if isinstance(record, Mapping) else '?'}"
    verdict = _get(record, "verdict", str, where)
    if verdict not in VERDICTS:
        raise CorpusError(f"{where}: verdict deve ser {', '.join(VERDICTS)}")
    rmse = _number(record, "rmse_m", where, 0, math.inf) if "rmse_m" in record else None
    return Outcome(_get(record, "pair_id", str, where), verdict, rmse)


def parse_result(document: Any) -> BenchmarkResult:
    where = "resultado do benchmark"
    _version(document, RESULT_SCHEMA_VERSION, where)
    candidate = _get(document, "candidate", Mapping, where)
    sha = _get(candidate, "sha256", str, where)
    digest = _get(document, "corpus_digest", str, where)
    split = _get(document, "split", str, where)
    if not HEX64.match(sha) or not HEX64.match(digest):
        raise CorpusError(f"{where}: sha256 inválido")
    if split not in SPLITS:
        raise CorpusError(f"{where}: partição desconhecida: {split}")
    return BenchmarkResult(
        corpus_id=_get(document, "corpus_id", str, where),
        corpus_digest=digest,
        candidate=(
            _get(candidate, "name", str, where),
            _get(candidate, "version", str, where),
            sha,
        ),
        split=split,
        outcomes=tuple(_outcome(o) for o in _get(document, "outcomes", list, where)),
    )


def parse_profile(document: Any) -> PromotionProfile:
    where = "perfil de promoção"
    _version(document, PROFILE_SCHEMA_VERSION, where)
    limits = _get(document, "limits", Mapping, where)
    split = _get(document, "deciding_split", str, where)
    classes = tuple(_get(limits, "negative_classes_required", list, where))
    if split not in SPLITS or split == "development":
        raise CorpusError(f"{where}: a decisão usa validation_protected ou holdout_blind")
    if not classes or any(c not in CLASSES for c in classes):
        raise CorpusError(f"{where}: negative_classes_required usa easy e/ou hard")
    return PromotionProfile(
        profile_id=_get(document, "profile_id", str, where),
        profile_version=_get(document, "profile_version", str, where),
        deciding_split=split,
        allow_contamination=_get(document, "allow_contamination", bool, where),
        false_accepts_max=_count(limits, "false_accepts_max", where, 0),
        out_of_tolerance_accepts_max=_count(limits, "out_of_tolerance_accepts_max", where, None),
        rmse_tolerance_m=_number(limits, "rmse_tolerance_m", where, 0, math.inf),
        positive_accept_rate_min=_number(limits, "positive_accept_rate_min", where, 0, 1),
        negative_classes_required=tuple(sorted(set(classes))),
    )
