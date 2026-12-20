"""The consent to download (EPIC-060 Lote 1, ADR-069 D3).

`acquisition-consent` 1.0.0 binds who consented, and when, to the exact preview (its
SHA-256), the exact policy (its SHA-256) and the scenes that needed consent. A preview that
changed (another scene, another size) has another SHA-256: the consent no longer holds.
"""

import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from .errors import AcquisitionError

CONSENT_VERSION = "1.0.0"
KEYS = {"schema_version", "preview_sha256", "policy_sha256", "scenes", "by", "at"}
HEX64 = re.compile(r"^[a-f0-9]{64}$")


def consent_document(
    preview_sha256: str, policy_sha256: str, scenes: Iterable[str], by: str, at: str
) -> dict[str, Any]:
    document = {"schema_version": CONSENT_VERSION, "preview_sha256": preview_sha256,
                "policy_sha256": policy_sha256, "scenes": sorted(set(scenes)), "by": by,
                "at": at}  # fmt: skip
    parse_consent(document)
    return document


def parse_consent(document: Any) -> dict[str, Any]:
    w = "consentimento"
    if not isinstance(document, Mapping) or set(document) != KEYS:
        raise AcquisitionError(f"{w}: chaves devem ser exatamente {', '.join(sorted(KEYS))}")
    if document["schema_version"] != CONSENT_VERSION:
        raise AcquisitionError(f"{w}: schema_version deve ser {CONSENT_VERSION}")
    for key in ("preview_sha256", "policy_sha256"):
        if not isinstance(document[key], str) or not HEX64.match(document[key]):
            raise AcquisitionError(f"{w}: {key} inválido")
    _scenes(document["scenes"], w)
    _who_when(document, w)
    return dict(document)


def _scenes(scenes: Any, w: str) -> None:
    if not isinstance(scenes, list) or not scenes or scenes != sorted(set(scenes)):
        raise AcquisitionError(f"{w}: scenes deve ser uma lista ordenada de cenas distintas")
    if not all(isinstance(s, str) and s for s in scenes):
        raise AcquisitionError(f"{w}: scenes deve ter só ids de cena")


def _who_when(document: Mapping[str, Any], w: str) -> None:
    if not isinstance(document["by"], str) or not document["by"].strip():
        raise AcquisitionError(f"{w}: by (quem consentiu) é obrigatório")
    try:
        when = datetime.fromisoformat(str(document["at"]))
    except ValueError as error:
        raise AcquisitionError(f"{w}: at deve ser data e hora ISO 8601") from error
    if when.tzinfo is None:
        raise AcquisitionError(f"{w}: at precisa do fuso horário")


def check_consent(
    document: Any, preview_sha256: str, policy_sha256: str, needed: Iterable[str]
) -> dict[str, Any]:
    """The consent, if it is the one of this preview, this policy and these scenes."""
    consent = parse_consent(document)
    if consent["preview_sha256"] != preview_sha256:
        raise AcquisitionError("consentimento de outra prévia: a prévia mudou, consinta de novo")
    if consent["policy_sha256"] != policy_sha256:
        raise AcquisitionError("consentimento de outra política de aquisição")
    if consent["scenes"] != sorted(set(needed)):
        raise AcquisitionError("consentimento de outras cenas que as que pedem consentimento")
    return consent
