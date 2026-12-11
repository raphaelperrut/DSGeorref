"""BC-009 domain: the matcher registry, the ModelPack manifest, the decision of whether a
pack may run and the ModelRunner contract (EPIC-050). No runtime, no model and no network
here."""

from .fields import RecoveryError
from .modelpack import MANIFEST_SCHEMA_VERSION, ModelPack, PackFile, pack_digest, parse_manifest
from .registry import (
    REGISTRY_SCHEMA_VERSION,
    STATUSES,
    Matcher,
    MatcherRegistry,
    PackPin,
    parse_registry,
)
from .runner import DEVICE, PRECISION, RunnerSettings, runtime_satisfies
from .verification import (
    VERIFICATION_SCHEMA_VERSION,
    Check,
    Found,
    verification_document,
    verify_pack,
)

__all__ = [
    "DEVICE",
    "MANIFEST_SCHEMA_VERSION",
    "PRECISION",
    "REGISTRY_SCHEMA_VERSION",
    "STATUSES",
    "VERIFICATION_SCHEMA_VERSION",
    "Check",
    "Found",
    "Matcher",
    "MatcherRegistry",
    "ModelPack",
    "PackFile",
    "PackPin",
    "RecoveryError",
    "RunnerSettings",
    "pack_digest",
    "parse_manifest",
    "parse_registry",
    "runtime_satisfies",
    "verification_document",
    "verify_pack",
]
