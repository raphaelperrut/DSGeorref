"""STORY-0075 (#187): the messaging contract honours the frozen lock-and-queue policy."""

import copy
import json
from pathlib import Path

import pytest
import yaml
from dsgeorref.contexts.job_orchestration.adapters.messaging.topology import CONTRACT, Topology
from dsgeorref.contexts.job_orchestration.domain.jobs.model import RESOURCE_CLASSES

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
POLICY = yaml.safe_load((ROOT / "contracts/operations/lock-and-queue-policy.yaml").read_text())
DOCUMENT = json.loads(CONTRACT.read_text(encoding="utf-8"))


def test_req_worker_002_few_durable_queues_by_workload_class():
    topology = Topology.load()
    assert set(topology.queues) == set(POLICY["broker"]["durable_queue_classes"])
    assert set(topology.class_to_queue) == RESOURCE_CLASSES
    assert {topology.queue_for(c) for c in RESOURCE_CLASSES} <= set(topology.queues.values())
    # No queue per job: names are fixed by the contract.
    assert all(name.startswith("dsgeorref.") for name in topology.queues.values())


def test_delivery_rules_match_the_policy():
    broker = POLICY["broker"]
    assert DOCUMENT["delivery"]["prefetch"] == broker["initial_prefetch"]
    assert DOCUMENT["message"]["max_bytes"] == broker["message_max_bytes"]
    assert broker["ack"] == "after authoritative commit"
    assert DOCUMENT["delivery"]["ack"].startswith("after the authoritative commit")
    assert DOCUMENT["message"]["binary_payloads"] == "forbidden"
    assert DOCUMENT["message"]["absolute_host_paths"].startswith("forbidden")
    assert "network I/O while lock held" in POLICY["database"]["prohibited"]


@pytest.mark.parametrize(
    "change",
    (
        lambda d: d.update(version="2.0.0"),
        lambda d: d["tasks"]["resource_class_to_queue"].pop("gpu"),
        lambda d: d["tasks"]["resource_class_to_queue"].update(gpu="nowhere"),
    ),
)
def test_untrusted_contract_fails_closed(tmp_path, change):
    document = copy.deepcopy(DOCUMENT)
    change(document)
    path = tmp_path / "messaging.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises((ValueError, KeyError)):
        Topology.load(path)
