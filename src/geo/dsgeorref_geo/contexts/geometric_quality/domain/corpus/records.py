"""The records of a corpus manifest (EPIC-021, ADR-053), frozen once parsed."""

from collections.abc import Mapping
from dataclasses import dataclass

# corpus manifest (1.1.0: pair.reference_window; 1.2.0: purpose; 1.3.0: the photo's turn)
SCHEMA_VERSION = "1.3.0"
READ_VERSIONS = ("1.1.0", "1.2.0", "1.3.0")
PURPOSES = ("benchmark", "operational")
GCP_SCHEMA_VERSION = "1.0.0"  # ground-truth file
SPLITS = ("development", "validation_protected", "holdout_blind")


class CorpusError(ValueError):
    """The manifest is malformed or breaks an invariant; nothing is promoted from it."""


@dataclass(frozen=True)
class Source:
    source_id: str
    kind: str
    custodian: str
    license: str
    owner: str


@dataclass(frozen=True)
class Asset:
    asset_id: str
    role: str
    source_id: str
    path: str
    sha256: str
    bytes: int
    decade: int
    leakage_group: str | None
    gsd_m: float | None = None  # approximate ground sample distance, metres


@dataclass(frozen=True)
class GcpSet:
    gcp_set_id: str
    target_asset_id: str
    reference_asset_id: str
    path: str
    sha256: str
    points: int


@dataclass(frozen=True)
class Pair:
    pair_id: str
    kind: str
    negative_class: str | None
    target_asset_id: str
    reference_asset_id: str
    gcp_set_id: str | None
    strata: Mapping[str, str | int]
    window: tuple[str, float, float, float, float] | None = None  # crs, xmin, ymin, xmax, ymax
    turn_deg: float = 0.0  # clockwise, to lie north up (approximate_location, 1.3.0)


@dataclass(frozen=True)
class Split:
    name: str
    leakage_groups: tuple[str, ...]
    contamination: str | None


@dataclass(frozen=True)
class Manifest:
    corpus_id: str
    corpus_version: str
    root_env: str
    strata: Mapping[str, tuple[str | int, ...]]
    sources: tuple[Source, ...]
    assets: tuple[Asset, ...]
    gcp_sets: tuple[GcpSet, ...]
    pairs: tuple[Pair, ...]
    splits: tuple[Split, ...]
    digest: str
    purpose: str = "benchmark"  # 1.2.0: operational lots have no ground truth
