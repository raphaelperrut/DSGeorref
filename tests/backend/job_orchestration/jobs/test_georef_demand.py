"""EPIC-023 Lote 4: the georeferencing stage declares its own demand (resource profile 1.6.0)."""

from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import resource_document
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile

GIB = 1 << 30


def test_georef_homography_reserves_its_measured_peak_not_its_class() -> None:
    profile = ResourceProfile.load(resource_document())
    demand = profile.demand("georef.homography", "standard")
    assert demand.memory_bytes == 2 * GIB and demand.vram_bytes == 0
    assert profile.demand("outro.estagio", "standard") == profile.classes["standard"]
