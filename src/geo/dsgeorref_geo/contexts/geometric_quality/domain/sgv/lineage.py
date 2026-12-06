"""Lineage and calibration of a QualityProfile (EPIC-025 Lote 1, REQ-QUAL-004, BP-002).

Both live inside the hashed profile document, so neither can change after the fact:
- `lineage`: official version or audited custom clone, the parent it derives from (by id,
  version and SHA-256), author, date and justification. A clone always has a parent.
- `calibration`: the evidence the thresholds rest on (corpus, digest, the development
  split and the SHA-256 of the calibration report); null while the profile is provisional,
  and required once it is not.
Where a profile stands in its life (candidate, official, retired) is the registry's
business (Lote 2), never the immutable document's.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import SgvError

ORIGINS = ("official", "custom")
LINEAGE_KEYS = ("origin", "parent", "author", "created", "justification")
PARENT_KEYS = ("profile_id", "profile_version", "sha256")
CALIBRATION_KEYS = ("corpus_id", "corpus_digest", "split", "report_sha256")
CALIBRATION_SPLIT = "development"
HEX64 = re.compile(r"^[a-f0-9]{64}$")
ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

Ref = tuple[str, str, str]  # profile_id, profile_version, sha256


@dataclass(frozen=True)
class Lineage:
    origin: str
    parent: Ref | None
    author: str
    created: str
    justification: str


@dataclass(frozen=True)
class Calibration:
    corpus_id: str
    corpus_digest: str
    split: str
    report_sha256: str


def _section(record: Any, keys: tuple[str, ...], where: str) -> Mapping[str, Any]:
    if not isinstance(record, Mapping) or set(record) != set(keys):
        raise SgvError(f"{where}: chaves devem ser exatamente {', '.join(keys)}")
    return record


def _text(
    record: Mapping[str, Any], key: str, where: str, pattern: re.Pattern[str] | None = None
) -> str:
    value = record[key]
    if not isinstance(value, str) or not value.strip() or (pattern and not pattern.match(value)):
        raise SgvError(f"{where}: {key} ausente ou inválido")
    return value


def _parent(record: Any, where: str) -> Ref | None:
    if record is None:
        return None
    section = _section(record, PARENT_KEYS, where)
    return (
        _text(section, "profile_id", where, ID),
        _text(section, "profile_version", where, VERSION),
        _text(section, "sha256", where, HEX64),
    )


def parse_lineage(record: Any, profile_id: str) -> Lineage:
    w = "perfil SGV.lineage"
    section = _section(record, LINEAGE_KEYS, w)
    origin = section["origin"]
    if origin not in ORIGINS:
        raise SgvError(f"{w}: origin deve ser official ou custom")
    parent = _parent(section["parent"], f"{w}.parent")
    if origin == "custom" and (parent is None or parent[0] == profile_id):
        raise SgvError(f"{w}: um clone exige perfil pai, com outro profile_id")
    justification = _text(section, "justification", w)
    if len(justification) > 2000 or len(_text(section, "author", w)) > 200:
        raise SgvError(f"{w}: autor ou justificativa longos demais")
    return Lineage(
        origin, parent, section["author"], _text(section, "created", w, DATE), justification
    )


def parse_calibration(record: Any, provisional: bool) -> Calibration | None:
    w = "perfil SGV.calibration"
    if record is None:
        if not provisional:
            raise SgvError(f"{w}: um perfil não provisório exige calibração (BP-002)")
        return None
    section = _section(record, CALIBRATION_KEYS, w)
    if section["split"] != CALIBRATION_SPLIT:
        raise SgvError(f"{w}: a calibração usa a partição {CALIBRATION_SPLIT}")
    return Calibration(
        _text(section, "corpus_id", w),
        _text(section, "corpus_digest", w, HEX64),
        CALIBRATION_SPLIT,
        _text(section, "report_sha256", w, HEX64),
    )
