"""Transport side of the outbox dispatcher (REQ-WORKER-007, REQ-EPIC-015).

TaskReady rows go to the queue of their resource class as a `run_unit` task carrying
only the TaskEnvelope; JobEvent rows go to the topic exchange of job events. Both are
persistent and published with broker confirmation, so returning means accepted.
"""

from typing import Any

from celery import Celery
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, check_envelope
from kombu.entity import Exchange

from .topology import Topology


class CeleryPublisher:
    def __init__(self, app: Celery, topology: Topology | None = None) -> None:
        self.app, self.topology = app, topology or Topology.load()
        self.events = Exchange(self.topology.event_exchange, type="topic", durable=True)

    def __call__(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "TaskReady":
            self._task(check_envelope(payload))
        elif kind == "JobEvent":
            self._event(payload)
        else:
            raise JobError("invalid_input")

    def _task(self, envelope: dict[str, Any]) -> None:
        queue = self.topology.queue_for(envelope["resource_class"])
        self.app.send_task(
            self.topology.task_name,
            args=[envelope],
            queue=queue,
            routing_key=queue,
            exchange=self.topology.task_exchange,
            serializer="json",
            delivery_mode="persistent",
            # The id is the attempt: a re-published offer keeps its identity.
            task_id=envelope["attempt_id"],
            retry=True,
            retry_policy={"max_retries": 3, "interval_start": 0.2, "interval_step": 0.5},
        )

    def _event(self, document: dict[str, Any]) -> None:
        with self.app.producer_or_acquire() as producer:
            producer.publish(
                document,
                exchange=self.events,
                routing_key=f"job.{document['job_id']}",
                serializer="json",
                delivery_mode="persistent",
                declare=[self.events],
                retry=True,
                retry_policy={"max_retries": 3, "interval_start": 0.2, "interval_step": 0.5},
            )
