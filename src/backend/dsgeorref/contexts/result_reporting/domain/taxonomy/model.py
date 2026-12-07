"""The versioned failure taxonomy (BC-012, EPIC-030 Lote 1, REQ-EPIC-038).

Every way an image can fail has one entry: a stable code, namespaced by its stage
(`matching.too_few_correspondences`), the bounded context and code that emit it, a
category, the evidence that proves it, probable causes in plain words, whether and how it
may be retried, and the safe actions offered to the operator.

Invariants (fail closed):
- codes and emitted (context, code) pairs are unique, and a code starts with its stage;
- only a technical transient failure is retried automatically, and `retry_later` is only
  offered for it; a geometry or quality failure is never retried automatically;
- actions come from a closed vocabulary that has no way to relax the SGV or a hard gate:
  a failure is fixed by better input, another reference or a human, never by lowering a
  threshold.

Retryability: `auto_retry` (the job retries the same spec by itself), `new_attempt` (only
a new versioned attempt, with another plan, reference or input, may succeed) and `never`
(nothing should be retried until a person fixes the cause outside the plan).
"""

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

TAXONOMY_SCHEMA_VERSION = "1.0.0"
STAGES = (
    "input",
    "acquisition",
    "reference_search",
    "matching",
    "verification",
    "provenance",
    "execution",
)
CATEGORIES = (
    "technical_transient",
    "technical_permanent",
    "input",
    "reference",
    "policy",
    "geometry",
    "quality",
)
RETRYABILITY = ("auto_retry", "new_attempt", "never")
ACTIONS = (
    "retry_later",
    "check_input_file",
    "provide_sheet_prior",
    "provide_approximate_location",
    "choose_other_reference",
    "widen_reference_search",
    "review_manually",
    "add_control_points",
    "adjust_egress_policy",
    "contact_administrator",
    "report_defect",
)
CONTEXTS = ("BC-003", "BC-005", "BC-006", "BC-007", "BC-010")
SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
CODE = re.compile(r"^[a-z_]+\.[a-z][a-z0-9_]{1,63}$")
SOURCE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
ENTRY_KEYS = (
    "code",
    "stage",
    "category",
    "source",
    "summary",
    "evidence",
    "probable_causes",
    "retryability",
    "actions",
    "deprecated",
)


class TaxonomyError(ValueError):
    """A taxonomy that breaks its contract; no diagnostic is built from it."""


@dataclass(frozen=True)
class Entry:
    code: str
    stage: str
    category: str
    source: tuple[str, str]  # bounded context, code it emits
    summary: str
    evidence: tuple[str, ...]
    probable_causes: tuple[str, ...]
    retryability: str
    actions: tuple[str, ...]
    deprecated: bool


@dataclass(frozen=True)
class Taxonomy:
    version: str
    entries: tuple[Entry, ...]

    def entry(self, code: str) -> Entry | None:
        return next((e for e in self.entries if e.code == code), None)

    def of(self, context: str, source_code: str) -> Entry | None:
        """The entry of a code a bounded context emits, or None when it is unknown."""
        return next((e for e in self.entries if e.source == (context, source_code)), None)


def _keys(record: Any, keys: tuple[str, ...], where: str) -> Mapping[str, Any]:
    if not isinstance(record, Mapping) or set(record) != set(keys):
        raise TaxonomyError(f"{where}: chaves devem ser exatamente {', '.join(keys)}")
    return record


def _text(value: Any, where: str, name: str, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(value, str) or not value.strip() or (pattern and not pattern.match(value)):
        raise TaxonomyError(f"{where}: {name} inválido")
    return value


def _texts(
    value: Any, where: str, name: str, allowed: tuple[str, ...] | None = None
) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or len(set(value)) != len(value):
        raise TaxonomyError(f"{where}: {name} deve ser uma lista não vazia, sem repetição")
    for item in value:
        _text(item, where, name)
        if allowed is not None and item not in allowed:
            raise TaxonomyError(f"{where}: {name} usa só {', '.join(allowed)}")
    return tuple(value)


def _one_of(value: Any, allowed: tuple[str, ...], where: str, name: str) -> str:
    if value not in allowed:
        raise TaxonomyError(f"{where}: {name} usa só {', '.join(allowed)}")
    return str(value)


def _entry(record: Any) -> Entry:
    where = f"taxonomia: {record.get('code') if isinstance(record, Mapping) else '?'}"
    record = _keys(record, ENTRY_KEYS, where)
    source = _keys(record["source"], ("context", "code"), f"{where}: source")
    if not isinstance(record["deprecated"], bool):
        raise TaxonomyError(f"{where}: deprecated deve ser booleano")
    return Entry(
        code=_text(record["code"], where, "code", CODE),
        stage=_one_of(record["stage"], STAGES, where, "stage"),
        category=_one_of(record["category"], CATEGORIES, where, "category"),
        source=(
            _one_of(source["context"], CONTEXTS, where, "source.context"),
            _text(source["code"], where, "source.code", SOURCE),
        ),
        summary=_text(record["summary"], where, "summary"),
        evidence=_texts(record["evidence"], where, "evidence"),
        probable_causes=_texts(record["probable_causes"], where, "probable_causes"),
        retryability=_one_of(record["retryability"], RETRYABILITY, where, "retryability"),
        actions=_texts(record["actions"], where, "actions", ACTIONS),
        deprecated=record["deprecated"],
    )


def _entry_violations(entry: Entry) -> list[str]:
    where, out = f"taxonomia: {entry.code}", []
    if not entry.code.startswith(f"{entry.stage}."):
        out.append(f"{where}: o código começa pela etapa {entry.stage}")
    automatic = entry.retryability == "auto_retry"
    if automatic != (entry.category == "technical_transient"):
        out.append(f"{where}: só falha técnica transitória é refeita automaticamente")
    if ("retry_later" in entry.actions) != automatic:
        out.append(f"{where}: retry_later só vale para auto_retry")
    return out


def taxonomy_violations(taxonomy: Taxonomy) -> list[str]:
    out = []
    for name, values in (
        ("código repetido", [e.code for e in taxonomy.entries]),
        ("origem repetida", [f"{e.source[0]}:{e.source[1]}" for e in taxonomy.entries]),
    ):
        out += [f"taxonomia: {name}: {k}" for k, n in sorted(Counter(values).items()) if n > 1]
    for entry in taxonomy.entries:
        out += _entry_violations(entry)
    return out


def parse_taxonomy(document: Any) -> Taxonomy:
    where = "taxonomia"
    record = _keys(document, ("schema_version", "taxonomy_version", "entries"), where)
    if record["schema_version"] != TAXONOMY_SCHEMA_VERSION:
        raise TaxonomyError(f"{where}: schema_version deve ser {TAXONOMY_SCHEMA_VERSION}")
    entries = record["entries"]
    if not isinstance(entries, list) or not entries:
        raise TaxonomyError(f"{where}: ao menos uma entrada")
    taxonomy = Taxonomy(
        version=_text(record["taxonomy_version"], where, "taxonomy_version", SEMVER),
        entries=tuple(_entry(e) for e in entries),
    )
    if problems := taxonomy_violations(taxonomy):
        raise TaxonomyError("; ".join(problems))
    return taxonomy


def _semver(version: str) -> tuple[int, int, int]:
    major, minor, patch = (int(p) for p in version.split("."))
    return major, minor, patch


def version_violations(old: Taxonomy, new: Taxonomy) -> list[str]:
    """What publishing `new` after `old` would break. A code never disappears (it is
    deprecated instead); within a major version a code keeps its stage, category, origin
    and retryability, and a new code needs at least a minor version."""
    before, after = _semver(old.version), _semver(new.version)
    if after <= before:
        return [f"a versão {new.version} não é posterior a {old.version}"]
    out, same_major = [], after[0] == before[0]
    for entry in old.entries:
        now = new.entry(entry.code)
        if now is None:
            out.append(f"código removido: {entry.code} (marque deprecated)")
        elif same_major and (now.stage, now.category, now.source, now.retryability) != (
            entry.stage,
            entry.category,
            entry.source,
            entry.retryability,
        ):
            out.append(f"{entry.code}: significado mudou sem versão maior")
    added = {e.code for e in new.entries} - {e.code for e in old.entries}
    if added and after[:2] == before[:2]:
        out.append(f"códigos novos exigem versão minor: {', '.join(sorted(added))}")
    return out
