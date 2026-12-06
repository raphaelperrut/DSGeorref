"""Reading an SGVVerdict 2.0.0 back (EPIC-024 Lote 1), fail closed.

Refused: unknown or reordered hard gates, a review gate repeated or outside the catalog,
an outcome that disagrees with its value and thresholds, a metric declared differently
from the catalog, a verdict or failure class other than the gates imply, a non-finite
number, or a missing field.
"""

import math
import re
from collections.abc import Mapping
from typing import Any

from .catalog import HARD_GATES, NOT_APPLICABLE, REVIEW_GATES, VERDICTS
from .profile import SgvError
from .verdict import (
    VERDICT_SCHEMA_VERSION,
    HardGate,
    ReviewGate,
    Verdict,
    declaration,
    failure_class_of,
    outcome,
    verdict_of,
)

HEX64 = re.compile(r"^[a-f0-9]{64}$")


def _get(record: Any, key: str, kind: type | tuple[type, ...], where: str) -> Any:
    if not isinstance(record, Mapping) or key not in record:
        raise SgvError(f"{where}: campo obrigatório ausente: {key}")
    value = record[key]
    if isinstance(value, bool) != (kind is bool) or not isinstance(value, kind):
        raise SgvError(f"{where}: campo {key} com tipo inválido")
    return value


def _finite(record: Any, key: str, where: str) -> float:
    value = float(_get(record, key, (int, float), where))
    if not math.isfinite(value):
        raise SgvError(f"{where}: {key} não finito")
    return value


def _hard(raw: Any) -> tuple[HardGate, ...]:
    gates = tuple(
        HardGate(
            _get(g, "name", str, "gate duro"),
            _get(g, "passed", bool, "gate duro"),
            g.get("value"),
            g.get("limit"),
            _get(g, "detail", str, "gate duro"),
        )
        for g in raw
    )
    if [g.name for g in gates] != list(HARD_GATES):
        raise SgvError("veredito: gates duros ausentes, repetidos ou fora da ordem do catálogo")
    return gates


def _review(raw: Any) -> tuple[ReviewGate, ...]:
    gates = []
    for g in raw:
        name = _get(g, "name", str, "gate revisável")
        if name not in REVIEW_GATES:
            raise SgvError(f"veredito: gate revisável desconhecido: {name}")
        value, accept, reject = (_finite(g, k, name) for k in ("value", "accept", "reject"))
        stated = _get(g, "outcome", str, name)
        if stated != outcome(name, value, accept, reject):
            raise SgvError(
                f"veredito: {name} diz {stated}, mas o valor e os limiares dizem outra coisa"
            )
        gates.append(ReviewGate(name, stated, value, accept, reject))
    if len({g.name for g in gates}) != len(gates):
        raise SgvError("veredito: gate revisável repetido")
    return tuple(gates)


def _metrics(raw: Any) -> dict[str, float | None]:
    if not isinstance(raw, Mapping):
        raise SgvError("veredito: metrics deve ser um objeto")
    out: dict[str, float | None] = {}
    for name, record in raw.items():
        if name not in REVIEW_GATES:
            raise SgvError(f"veredito: métrica fora do catálogo: {name}")
        declared = {
            k: record.get(k) if isinstance(record, Mapping) else None
            for k in declaration(REVIEW_GATES[name][0])
        }
        if declared != declaration(REVIEW_GATES[name][0]):
            raise SgvError(
                f"veredito: {name} declarada com espaço, unidade, direção ou normalização errados"
            )
        value = record.get("value")
        out[name] = None if value is None else _finite(record, "value", name)
    return out


def parse_verdict(document: Any, estimated: bool = True) -> Verdict:
    """`estimated`: whether the candidate had a homography (decides `no_candidate`)."""
    w = "veredito"
    if _get(document, "schema_version", str, w) != VERDICT_SCHEMA_VERSION:
        raise SgvError(f"{w}: schema_version deve ser {VERDICT_SCHEMA_VERSION}")
    if _get(document, "not_applicable", list, w) != list(NOT_APPLICABLE):
        raise SgvError(f"{w}: not_applicable fora do catálogo")
    hard, review = (
        _hard(_get(document, "hard_gates", list, w)),
        _review(_get(document, "review_gates", list, w)),
    )
    stated = _get(document, "verdict", str, w)
    if stated not in VERDICTS or stated != verdict_of(hard, review):
        raise SgvError(f"{w}: o veredito {stated!r} não é o que os gates implicam")
    if document.get("failure_class") != failure_class_of(hard, review, estimated):
        raise SgvError(f"{w}: failure_class não é a que os gates implicam")
    profile = _get(document, "profile", Mapping, w)
    shas = [
        _get(document, "candidate_sha256", str, w),
        _get(profile, "sha256", str, w),
        _get(document, "evidence_digest", str, w),
    ]
    if not all(HEX64.match(s) for s in shas):
        raise SgvError(f"{w}: sha256 inválido")
    return Verdict(
        candidate_id=_get(document, "candidate_id", str, w),
        candidate_sha256=shas[0],
        profile=(
            _get(profile, "profile_id", str, w),
            _get(profile, "profile_version", str, w),
            shas[1],
        ),
        verifier_version=_get(document, "verifier_version", str, w),
        verdict=stated,
        failure_class=document.get("failure_class"),
        hard_gates=hard,
        review_gates=review,
        metrics=_metrics(_get(document, "metrics", Mapping, w)),
        evidence_digest=shas[2],
    )
