"""Queue topology and worker settings from the messaging contract (EPIC-015)."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dsgeorref.contexts.job_orchestration.domain.jobs.model import RESOURCE_CLASSES

CONTRACT = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "runner-direto-e-celery-rabbitmq-sobre-o-mesmo-nucleo/messaging.json"
)
SUPPORTED = "1.3.0"


@dataclass(frozen=True)
class Topology:
    task_exchange: str
    event_exchange: str
    task_name: str
    queues: dict[str, str]
    class_to_queue: dict[str, str]
    prefetch: int
    max_tasks_per_child: int
    max_memory_per_child_kib: int
    quarantine_exchange: str
    quarantine_queue: str
    intervals: dict[str, int]
    maintenance_tasks: dict[str, str]

    @property
    def maintenance_queue(self) -> str:
        return self.queues["maintenance"]

    def queue_for(self, resource_class: str) -> str:
        return self.queues[self.class_to_queue[resource_class]]

    @classmethod
    def load(cls, path: Path = CONTRACT) -> "Topology":
        document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if document["version"] != SUPPORTED:
            raise ValueError("unsupported messaging contract")
        tasks, worker = document["tasks"], document["worker"]
        mapping = dict(tasks["resource_class_to_queue"])
        queues = dict(tasks["queues"])
        if set(mapping) != RESOURCE_CLASSES or not set(mapping.values()) <= set(queues):
            raise ValueError("every resource class needs a declared queue")
        if document["maintenance_tasks"]["queue"] not in queues:
            raise ValueError("maintenance tasks need a declared queue")
        return cls(
            tasks["exchange"]["name"],
            document["events"]["exchange"]["name"],
            tasks["task_name"],
            queues,
            mapping,
            int(document["delivery"]["prefetch"]),
            int(worker["max_tasks_per_child"]),
            int(worker["max_memory_per_child_kib"]),
            document["quarantine"]["exchange"]["name"],
            document["quarantine"]["queue"],
            {
                name: int(document["supervisor"][f"{name}_interval_seconds"])
                for name in ("dispatch", "recover", "contain", "drain")
            },
            dict(document["maintenance_tasks"]["tasks"]),
        )
