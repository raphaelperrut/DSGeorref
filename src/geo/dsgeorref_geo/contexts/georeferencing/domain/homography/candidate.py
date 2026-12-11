"""The homography candidate of a target-reference pair (EPIC-023, ADR-045, REQ-HOM-001).

A candidate is what the estimator produced, never a verdict: the SGV (BC-007) accepts or
rejects it. It says which inputs (SHA-256), which profile (hash) and which seed made it,
and with which libraries. A failed estimation is a candidate with `status` failed, a
coded reason and no homography; nothing falls back to another model.

1.1.0 (EPIC-024 Lote 1) carries the inlier correspondences in the contract spaces (the SGV
measures coverage, residuals and stability on them) and where the reference window came
from (the corpus manifest, the probable search with its rank, or a direct call).

1.3.0 (EPIC-050 Lote 2) is the candidate of an AI matcher: it names the matcher, the
ModelPack and the runtime (matcher.py); levels are optional in it. A classic candidate
is written as before, 1.1.0 or 1.2.0, with no matcher.

1.4.0 (EPIC-051 Lote 1, REQ-EST-001) says which estimator made it (estimator.py): the
method, its numbers and the implementation (id, version, settings and their SHA-256).
Every candidate written from then on is 1.4.0, classic or AI: `matcher` and `levels` are
always present, null when there is no AI matcher or no pyramid. 1.1.0 to 1.3.0 are still
read as they were, with no estimation record.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import field as default
from typing import Any

from .errors import GeoreferencingError
from .estimator import EstimatorUse, estimator_use_document, parse_estimator_use
from .fields import choice, field, integer, number, optional, section
from .matcher import MatcherUse, matcher_use_document, parse_matcher_use
from .spaces import Homography, MapFrame

CANDIDATE_SCHEMA_VERSION = "1.2.0"
SINGLE_LEVEL_VERSION = "1.1.0"
MATCHER_VERSION = "1.3.0"  # an AI matcher made it (EPIC-050)
ESTIMATION_VERSION = "1.4.0"  # names its estimator (EPIC-051); what is written now
VERSIONS = (SINGLE_LEVEL_VERSION, CANDIDATE_SCHEMA_VERSION, MATCHER_VERSION, ESTIMATION_VERSION)
LEVEL_STATUSES = ("accepted", "rejected", "failed")
SOURCES = ("manifest", "search", "direct")
ORIGINS = ("coarse_match", "prior_grid")
FAILURES = (
    "no_overlap",
    "too_few_features",
    "too_few_correspondences",
    "degenerate_configuration",
    "estimation_failed",
    "non_invertible",
)
HEX64 = re.compile(r"^[a-f0-9]{64}$")
COUNTS = ("target_features", "reference_features", "candidates", "inliers")


Inlier = tuple[float, float, float, float]  # target x, y -> easting, northing


@dataclass(frozen=True)
class Level:
    """One level of the pyramid in a candidate's history (EPIC-047)."""

    gsd_m: float
    status: str  # accepted: its homography is the candidate's (so far); rejected; failed
    counts: tuple[int, int, int, int]  # as COUNTS, at this level
    rmse_px: float | None  # inlier residual, this level's pixels
    reason: str | None  # why it did not replace the previous level


@dataclass(frozen=True)
class WindowOrigin:
    source: str = "direct"  # manifest | search | direct
    rank: int | None = None
    origin: str | None = None  # coarse_match | prior_grid (search only)
    score: float | None = None


@dataclass(frozen=True)
class HomographyCandidate:
    candidate_id: str
    target_sha256: str
    target_size: tuple[int, int]  # width, height
    reference_sha256: str
    frame: MapFrame
    window: tuple[float, float, float, float]
    profile: tuple[str, str, str]  # id, version, sha256
    homography: Homography | None
    failure: tuple[str, str] | None  # code, detail
    counts: tuple[int, int, int, int]  # see COUNTS
    residuals: tuple[float, float] | None  # inlier RMSE: target px, reference m
    seed: int
    libraries: Mapping[str, str]
    inliers: tuple[Inlier, ...] | None = None
    window_origin: WindowOrigin = default(default_factory=WindowOrigin)
    levels: tuple[Level, ...] | None = None  # coarse-to-fine history (EPIC-047)
    matcher: MatcherUse | None = None  # the AI matcher that made it (EPIC-050); None: classic
    estimation: EstimatorUse | None = None  # the estimator (EPIC-051); None: before 1.4.0

    @property
    def status(self) -> str:
        return "estimated" if self.homography is not None else "failed"


def _sha(record: Mapping[str, Any], where: str) -> str:
    value: str = field(record, "sha256", str, where)
    if not HEX64.match(value):
        raise GeoreferencingError(f"{where}: sha256 inválido")
    return value


def _window(reference: Mapping[str, Any], where: str) -> tuple[float, float, float, float]:
    raw = field(reference, "window", list, where)
    values = [number({"v": v}, "v", where, -1e12, 1e12) for v in raw]
    if len(values) != 4 or not (values[0] < values[2] and values[1] < values[3]):
        raise GeoreferencingError(f"{where}: window deve ser xmin, ymin, xmax, ymax")
    return values[0], values[1], values[2], values[3]


def _outcome(document: Mapping[str, Any], frame: MapFrame) -> tuple[Any, Any, Any]:
    w = "candidato"
    status = choice(document, "status", w, ("estimated", "failed"))
    failure, residuals = optional(document, "failure", w), optional(document, "residuals", w)
    if status == "failed":
        if failure is None or document.get("homography") is not None or residuals is not None:
            raise GeoreferencingError(f"{w}: falha exige failure e nenhuma homografia ou resíduo")
        reason = (choice(failure, "code", w, FAILURES), field(failure, "detail", str, w))
        return None, reason, None
    if failure is not None or residuals is None:
        raise GeoreferencingError(f"{w}: candidato estimado exige resíduos e nenhuma falha")
    errors = (
        number(residuals, "inlier_rmse_target_px", w, 0, 1e12),
        number(residuals, "inlier_rmse_reference_m", w, 0, 1e12),
    )
    return Homography.of(field(document, "homography", list, w), frame), None, errors


def _points(raw: Any, where: str) -> list[tuple[float, float]]:
    if not isinstance(raw, list):
        raise GeoreferencingError(f"{where}: lista de pontos esperada")
    out = []
    for p in raw:
        if not isinstance(p, list) or len(p) != 2:
            raise GeoreferencingError(f"{where}: cada ponto tem dois números")
        out.append(
            (
                number({"v": p[0]}, "v", where, -1e12, 1e12),
                number({"v": p[1]}, "v", where, -1e12, 1e12),
            )
        )
    return out


def _inliers(document: Mapping[str, Any], estimated: bool, count: int) -> tuple[Inlier, ...] | None:
    w = "candidato.inliers"
    record = optional(document, "inliers", "candidato")
    if record is None:
        if estimated:
            raise GeoreferencingError(f"{w}: candidato estimado exige os inliers")
        return None
    if not estimated:
        raise GeoreferencingError(f"{w}: candidato que falhou não tem inliers")
    src, dst = _points(record.get("target_px"), w), _points(record.get("reference_xy"), w)
    if len(src) != len(dst) or len(src) < 4 or len(src) != count:
        raise GeoreferencingError(
            f"{w}: listas de tamanhos diferentes ou fora da contagem de inliers"
        )
    return tuple((a[0], a[1], b[0], b[1]) for a, b in zip(src, dst, strict=True))


def _origin(document: Mapping[str, Any]) -> WindowOrigin:
    w = "candidato.window_origin"
    record = section(document, "window_origin", "candidato")
    source = choice(record, "source", w, SOURCES)
    rank, origin, score = record.get("rank"), record.get("origin"), record.get("score")
    if source != "search":
        if (rank, origin, score) != (None, None, None):
            raise GeoreferencingError(f"{w}: rank, origin e score só existem para a busca")
        return WindowOrigin(source)
    return WindowOrigin(
        source,
        integer(record, "rank", w, 1),
        choice(record, "origin", w, ORIGINS),
        number(record, "score", w, 0, 1),
    )


def _level(record: Any, w: str) -> Level:
    status = choice(record, "status", w, LEVEL_STATUSES)
    rmse, reason = record.get("rmse_px"), record.get("reason")
    if set(record) != {"gsd_m", "status", "correspondences", "rmse_px", "reason"}:
        raise GeoreferencingError(f"{w}: nível com chaves faltando ou inesperadas")
    if (status == "accepted") != (reason is None) or (rmse is not None and not rmse >= 0):
        raise GeoreferencingError(f"{w}: nível aceito sem motivo, ou recusado com motivo")
    counts = tuple(integer(section(record, "correspondences", w), k, w, 0) for k in COUNTS)
    return Level(
        number(record, "gsd_m", w, 0.0, 1e6, open_low=True), status,
        (counts[0], counts[1], counts[2], counts[3]),
        None if rmse is None else float(rmse), None if reason is None else str(reason),
    )  # fmt: skip


def _levels(document: Any, version: str, w: str) -> tuple[Level, ...] | None:
    if version == SINGLE_LEVEL_VERSION:
        if "levels" in document:
            raise GeoreferencingError(f"{w}: levels só existe a partir da 1.2.0")
        return None
    if version in (MATCHER_VERSION, ESTIMATION_VERSION) and document.get("levels") is None:
        if "levels" not in document:
            raise GeoreferencingError(f"{w}: levels é obrigatório (lista ou null)")
        return None
    raw = field(document, "levels", list, w)
    if not raw:
        raise GeoreferencingError(f"{w}: levels vazio")
    return tuple(_level(r, f"{w}.levels") for r in raw)


def parse_candidate(document: Any) -> HomographyCandidate:
    w = "candidato"
    version = field(document, "schema_version", str, w)
    if version not in VERSIONS:
        raise GeoreferencingError(f"{w}: schema_version deve ser {', '.join(VERSIONS)}")
    if (version in (MATCHER_VERSION, ESTIMATION_VERSION)) != ("matcher" in document):
        raise GeoreferencingError(f"{w}: matcher existe só (e sempre) a partir da 1.3.0")
    if (version == ESTIMATION_VERSION) != ("estimation" in document):
        raise GeoreferencingError(f"{w}: estimation existe só (e sempre) na {ESTIMATION_VERSION}")
    target, reference = section(document, "target", w), section(document, "reference", w)
    profile, counts = section(document, "profile", w), section(document, "correspondences", w)
    determinism = section(document, "determinism", w)
    choice(target, "pixel_space", w, ("target_pixel_corner_origin",))
    choice(reference, "axis_order", w, ("easting_northing",))
    choice(reference, "unit", w, ("metre",))
    frame = MapFrame(field(reference, "crs", str, w))
    homography, failure, residuals = _outcome(document, frame)
    libraries = field(determinism, "libraries", Mapping, w)
    if not libraries or not all(isinstance(v, str) and v for v in libraries.values()):
        raise GeoreferencingError(f"{w}: libraries deve listar as versões usadas")
    found = tuple(integer(counts, k, w, 0) for k in COUNTS)
    return HomographyCandidate(
        candidate_id=field(document, "candidate_id", str, w),
        target_sha256=_sha(target, w),
        target_size=(integer(target, "width", w, 1), integer(target, "height", w, 1)),
        reference_sha256=_sha(reference, w),
        frame=frame,
        window=_window(reference, w),
        profile=(
            field(profile, "profile_id", str, w),
            field(profile, "profile_version", str, w),
            _sha(profile, w),
        ),
        homography=homography,
        failure=failure,
        counts=(found[0], found[1], found[2], found[3]),
        residuals=residuals,
        seed=integer(determinism, "seed", w, 0),
        libraries=dict(libraries),
        inliers=_inliers(document, homography is not None, found[3]),
        window_origin=_origin(document),
        levels=_levels(document, version, w),
        matcher=_matcher(document, version, w),
        estimation=None
        if version != ESTIMATION_VERSION
        else parse_estimator_use(document["estimation"], f"{w}.estimation"),
    )


def _matcher(document: Any, version: str, w: str) -> MatcherUse | None:
    raw = document.get("matcher")
    if version == MATCHER_VERSION or (version == ESTIMATION_VERSION and raw is not None):
        return parse_matcher_use(raw, f"{w}.matcher")
    return None


def _version(candidate: HomographyCandidate) -> str:
    if candidate.estimation is not None:
        return ESTIMATION_VERSION
    if candidate.matcher is not None:
        return MATCHER_VERSION
    return SINGLE_LEVEL_VERSION if candidate.levels is None else CANDIDATE_SCHEMA_VERSION


def candidate_document(candidate: HomographyCandidate) -> dict[str, Any]:
    """The JSON document of a candidate; `parse_candidate` reads it back unchanged."""
    width, height = candidate.target_size
    failure = candidate.failure
    residuals = candidate.residuals
    document: dict[str, Any] = {
        "schema_version": _version(candidate),
        "candidate_id": candidate.candidate_id,
        "status": candidate.status,
        "target": {
            "sha256": candidate.target_sha256,
            "width": width,
            "height": height,
            "pixel_space": "target_pixel_corner_origin",
        },
        "reference": {
            "sha256": candidate.reference_sha256,
            "crs": candidate.frame.crs,
            "axis_order": "easting_northing",
            "unit": "metre",
            "window": list(candidate.window),
        },
        "profile": dict(
            zip(("profile_id", "profile_version", "sha256"), candidate.profile, strict=True)
        ),
        "homography": None if candidate.homography is None else candidate.homography.rows(),
        "failure": None if failure is None else {"code": failure[0], "detail": failure[1]},
        "correspondences": dict(zip(COUNTS, candidate.counts, strict=True)),
        "residuals": None
        if residuals is None
        else {"inlier_rmse_target_px": residuals[0], "inlier_rmse_reference_m": residuals[1]},
        "inliers": None
        if candidate.inliers is None
        else {
            "target_px": [[x, y] for x, y, _, _ in candidate.inliers],
            "reference_xy": [[e, n] for _, _, e, n in candidate.inliers],
        },
        "determinism": {"seed": candidate.seed, "libraries": dict(candidate.libraries)},
        "window_origin": {
            "source": candidate.window_origin.source,
            "rank": candidate.window_origin.rank,
            "origin": candidate.window_origin.origin,
            "score": candidate.window_origin.score,
        },
    }
    if candidate.levels is not None:
        document["levels"] = [
            {
                "gsd_m": level.gsd_m,
                "status": level.status,
                "correspondences": dict(zip(COUNTS, level.counts, strict=True)),
                "rmse_px": level.rmse_px,
                "reason": level.reason,
            }
            for level in candidate.levels
        ]
    return _records(document, candidate)


def _records(document: dict[str, Any], candidate: HomographyCandidate) -> dict[str, Any]:
    """matcher (1.3.0 on) and estimation (1.4.0); levels is then always present."""
    if candidate.matcher is not None or candidate.estimation is not None:
        matcher = candidate.matcher
        document["matcher"] = None if matcher is None else matcher_use_document(matcher)
        document.setdefault("levels", None)
    if candidate.estimation is not None:
        document["estimation"] = estimator_use_document(candidate.estimation)
    return document
