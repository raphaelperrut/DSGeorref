"""Detection of denial bursts over audited BC-002 decisions (T22, STORY-0248).

Pure evaluation: counts of DENIED observations in one window are grouped by each
rule's key and compared with its threshold. Rules are versioned data; an unknown
version or a malformed rule is a configuration error, never "no alerts".
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

SUPPORTED = "1.0.0"
KEYS = ("action", "reason", "target", "actor")
SEVERITIES = ("warning", "critical")


class RulesError(ValueError):
    """The detection configuration cannot be trusted."""


@dataclass(frozen=True)
class Rule:
    name: str
    key: tuple[str, ...]
    threshold: int
    severity: str


@dataclass(frozen=True)
class Rules:
    window_seconds: int
    rules: tuple[Rule, ...]

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "Rules":
        try:
            if document["version"] != SUPPORTED:
                raise RulesError("unsupported rules version")
            window = document["window_seconds"]
            if type(window) is not int or not 60 <= window <= 86400:
                raise RulesError("window out of range")
            rules = tuple(_rule(item) for item in document["rules"])
        except (KeyError, TypeError) as error:
            raise RulesError("malformed rules") from error
        if not rules or len({rule.name for rule in rules}) != len(rules):
            raise RulesError("rules must be non-empty and uniquely named")
        return cls(window, rules)


def _rule(item: Mapping[str, Any]) -> Rule:
    key, threshold = tuple(item["key"]), item["threshold"]
    if not set(key) <= set(KEYS) or len(set(key)) != len(key):
        raise RulesError("unknown key")
    if type(threshold) is not int or threshold < 1 or item["severity"] not in SEVERITIES:
        raise RulesError("invalid threshold or severity")
    if not isinstance(item["name"], str) or not item["name"]:
        raise RulesError("unnamed rule")
    return Rule(item["name"], key, threshold, item["severity"])


def evaluate(counts: Iterable[Mapping[str, Any]], rules: Rules) -> list[dict[str, Any]]:
    """Alerts, most severe first; rows missing a keyed field do not feed that rule."""
    rows = list(counts)
    alerts = []
    for rule in rules.rules:
        grouped: Counter[tuple[str, ...]] = Counter()
        for row in rows:
            values = tuple(row.get(field) for field in rule.key)
            if any(value is None for value in values):
                continue
            grouped[tuple(str(value) for value in values)] += int(row["denials"])
        for values, denials in sorted(grouped.items()):
            if denials >= rule.threshold:
                alerts.append(
                    {
                        "rule": rule.name,
                        "severity": rule.severity,
                        "key": dict(zip(rule.key, values, strict=True)),
                        "denials": denials,
                        "threshold": rule.threshold,
                        "window_seconds": rules.window_seconds,
                    }
                )
    alerts.sort(key=lambda alert: (SEVERITIES.index(alert["severity"]) * -1, alert["rule"]))
    return alerts
