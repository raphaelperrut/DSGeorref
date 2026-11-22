"""REQ-NET-001 checker: only the ingress publishes beyond loopback, and only over TLS.

Reads Compose manifests (short and long port syntax, network_mode) and reports
findings instead of guessing: an unparseable port is itself a finding.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

# Docker publishes on every interface when no host IP is given; this is what we detect.
# value compared against, never bound
ALL_INTERFACES = "0.0.0.0"  # nosec B104


@dataclass(frozen=True)
class Policy:
    ingress: frozenset[str]
    tls_ports: frozenset[int]
    loopback: frozenset[str]

    @classmethod
    def load(cls, document: dict[str, Any]) -> "Policy":
        return cls(
            frozenset(document["ingress_services"]),
            frozenset(int(port) for port in document["ingress_tls_ports"]),
            frozenset(document["loopback_hosts"]),
        )


@dataclass(frozen=True)
class Binding:
    host_ip: str
    published: str
    target: int | None


def _short(entry: str) -> Binding:
    body = entry.split("/")[0]
    if body.startswith("["):
        host, _, rest = body[1:].partition("]:")
        published, _, target = rest.rpartition(":")
        return Binding(host, published, _port(target))
    parts = body.split(":")
    if len(parts) == 1:
        return Binding(ALL_INTERFACES, parts[0], _port(parts[0]))
    if len(parts) == 2:
        return Binding(ALL_INTERFACES, parts[0], _port(parts[1]))
    return Binding(":".join(parts[:-2]) or ALL_INTERFACES, parts[-2], _port(parts[-1]))


def _port(value: Any) -> int | None:
    try:
        return int(str(value).split("-")[0])
    except ValueError:
        return None


def bindings(spec: dict[str, Any]) -> list[Binding]:
    found = []
    for entry in spec.get("ports") or []:
        if isinstance(entry, dict):
            found.append(
                Binding(
                    str(entry.get("host_ip") or ALL_INTERFACES),
                    str(entry.get("published", "")),
                    _port(entry.get("target")),
                )
            )
        else:
            found.append(_short(str(entry)))
    return found


def findings(manifest: dict[str, Any], policy: Policy, source: str = "") -> list[str]:
    problems = []
    for name, spec in (manifest.get("services") or {}).items():
        spec = spec or {}
        ingress = name in policy.ingress
        if spec.get("network_mode") == "host" and not ingress:
            problems.append(f"{source}:{name}:host_network")
        for binding in bindings(spec):
            if binding.host_ip in policy.loopback:
                continue
            if not ingress:
                problems.append(f"{source}:{name}:published_beyond_loopback")
            elif binding.target is None or binding.target not in policy.tls_ports:
                problems.append(f"{source}:{name}:ingress_without_tls")
    return problems


def scan(root: Path, patterns: Iterable[str], policy: Policy) -> list[str]:
    problems = []
    for pattern in patterns:
        for path in sorted(root.glob(pattern)):
            if "node_modules" in path.parts:
                continue
            document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            problems += findings(document, policy, str(path.relative_to(root)))
    return sorted(set(problems))
