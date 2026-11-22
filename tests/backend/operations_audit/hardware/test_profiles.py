"""STORY-0511/0512: ExecutionProfiles contract and eligibility (REQ-HW-001, REQ-SDR-003)."""

import copy
import json
import sys

import pytest
from dsgeorref.contexts.operations_audit.adapters.hardware.runtime import PROFILES, load_catalog
from dsgeorref.contexts.operations_audit.domain.hardware.model import (
    Catalog,
    ProfileError,
    eligibility,
)
from fakes import GIB, gpu, snapshot

DOCUMENT = json.loads(PROFILES.read_text(encoding="utf-8"))


def decide(host):
    return {d["profileId"]: d for d in eligibility(load_catalog(), host)}


def test_cpu_baseline_gpu_optional_no_silent_fallback(monkeypatch):
    class NoAccelerators:
        def find_spec(self, fullname, path=None, target=None):
            if fullname.split(".")[0] in {"torch", "cupy", "tensorflow", "pycuda", "pynvml"}:
                pytest.fail(f"preflight attempted accelerator import: {fullname}")

    monkeypatch.setattr(sys, "meta_path", [NoAccelerators(), *sys.meta_path])
    cpu_only = decide(snapshot())
    assert cpu_only["cpu-classic"]["available"] is True
    assert (
        cpu_only["gpu-accelerated"]["available"],
        cpu_only["gpu-accelerated"]["reasonCode"],
    ) == (
        False,
        "gpu_absent",
    )
    # GPU profiles without a declared fallback offer none; nothing switches by itself.
    assert cpu_only["gpu-accelerated"]["fallback"] is None
    hybrid = cpu_only["hybrid"]
    assert hybrid["available"] is False and hybrid["fallback"]["profileId"] == "cpu-classic"
    assert hybrid["fallback"]["reason"]
    accelerated = decide(snapshot(gpu_state="present", gpus=[gpu()]))
    assert all(d["available"] for d in accelerated.values())
    assert all(d["fallback"] is None for d in accelerated.values())


@pytest.mark.parametrize(
    ("host", "profile", "reason"),
    (
        (snapshot(cores=1), "cpu-classic", "insufficient_cores"),
        (snapshot(memory=2 * GIB), "cpu-classic", "insufficient_memory"),
        (snapshot(disk_free=GIB // 2), "cpu-classic", "insufficient_disk"),
        (snapshot(gpu_state="probe_failed"), "gpu-accelerated", "gpu_probe_failed"),
        (
            snapshot(gpu_state="present", gpus=[gpu(vram=2 * GIB)]),
            "gpu-accelerated",
            "insufficient_vram",
        ),
        (snapshot(gpu_state="present", gpus=[gpu(vram=3 * GIB)]), "hybrid", None),
    ),
)
def test_each_unmet_requirement_has_its_reason(host, profile, reason):
    assert decide(host)[profile]["reasonCode"] == reason


def test_missing_directory_is_not_free_space():
    host = snapshot()
    host = type(host)(**{**host.__dict__, "disks": {}})
    assert decide(host)["cpu-classic"]["reasonCode"] == "disk_unavailable"


def test_probe_failure_is_never_reported_as_absence():
    failed = decide(snapshot(gpu_state="probe_failed"))
    assert {d["reasonCode"] for d in failed.values() if not d["available"]} == {"gpu_probe_failed"}


def test_nondeterministic_profiles_declare_probes_and_bounded_consensus():
    catalog = load_catalog()
    for profile in catalog.profiles:
        if profile.kind == "cpu":
            assert profile.determinism == {"class": "deterministic"}
        else:
            declared = profile.determinism
            assert declared["class"] == "nondeterministic"
            assert 2 <= declared["repeatability_probes"] <= declared["max_consensus_runs"]


def mutate(path, value):
    document = copy.deepcopy(DOCUMENT)
    target = document
    for key in path[:-1]:
        target = target[key]
    if value is KeyError:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return document


@pytest.mark.parametrize(
    ("path", "value"),
    (
        (("version",), "2.0.0"),
        (("baseline",), "gpu-accelerated"),
        (("baseline",), "absent"),
        (("profiles",), []),
        (("profiles", 1, "id"), "cpu-classic"),
        (("profiles", 0, "requires", "gpu"), {"min_devices": 1, "vram_budget_bytes": 1}),
        (("profiles", 1, "requires", "gpu"), KeyError),
        (("profiles", 1, "requires", "gpu", "vram_budget_bytes"), 0),
        (("profiles", 0, "requires", "min_memory_bytes"), "4GiB"),
        (("profiles", 0, "requires", "min_logical_cores"), True),
        (("profiles", 1, "fallback"), {"allowed": True, "to": "cpu-classic"}),
        (
            ("profiles", 1, "fallback"),
            {
                "allowed": True,
                "to": "hybrid",
                "equivalence": "same_algorithm_same_quality",
                "reason": "x",
            },
        ),
        (
            ("profiles", 0, "fallback"),
            {
                "allowed": True,
                "to": "cpu-classic",
                "equivalence": "same_algorithm_same_quality",
                "reason": "x",
            },
        ),
        (("profiles", 1, "fallback"), {"allowed": "yes"}),
        (("profiles", 1, "determinism"), {"class": "deterministic", "repeatability_probes": 3}),
        (("profiles", 1, "determinism"), {"class": "nondeterministic"}),
        (("profiles", 1, "determinism", "repeatability_probes"), 1),
        (("profiles", 1, "determinism", "max_consensus_runs"), 2),
        (("profiles", 2, "kind"), "quantum"),
    ),
)
def test_untrusted_profiles_fail_closed(path, value):
    with pytest.raises(ProfileError):
        Catalog.load(mutate(path, value))


def test_published_profiles_keep_a_cpu_baseline():
    catalog = load_catalog()
    assert catalog.get(catalog.baseline).kind == "cpu"
    assert {profile.kind for profile in catalog.profiles} == {"cpu", "gpu", "hybrid"}
