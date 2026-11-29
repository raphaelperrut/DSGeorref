"""Lote 3: BC-013 backup and restore validation as maintenance tasks (EPIC-015)."""

import os
import uuid

import pytest
from celery.exceptions import Reject
from dsgeorref.contexts.artifact_provenance.adapters.backup.runtime import build_maintenance
from dsgeorref.contexts.artifact_provenance.application.backup.service import deferred
from dsgeorref.contexts.job_orchestration.adapters.messaging.celery_app import (
    build_celery,
    declare,
    task_queues,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.maintenance import (
    MaintenancePublisher,
    register_maintenance,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.topology import Topology


def account(dsn):
    """A fresh account row for requested_by; BC-013 stores who asked."""
    import psycopg

    actor = uuid.uuid4()
    with psycopg.connect(dsn) as connection:
        connection.execute(
            "INSERT INTO identity.accounts VALUES (%s, %s, %s, %s, 'active', 1, false)",
            (
                actor,
                f"ops-{actor.hex[:8]}",
                "$argon2id$v=19$m=65536,t=3,p=4$c2FsdHNhbHQ$aGFzaGhhc2g",
                "0" * 64,
            ),
        )
    return actor


def taken(app, topology):
    queue = {q.name: q for q in task_queues(topology)}[topology.maintenance_queue]
    with app.connection_for_read() as connection, connection.SimpleQueue(queue) as simple:
        found = []
        while True:
            try:
                message = simple.get(timeout=1)
            except simple.Empty:
                return found
            (args, _kwargs, _embed) = message.payload
            found.append((message.headers["task"], *args))
            message.ack()


@pytest.fixture
def maintenance(provenance, broker_url):
    registry, dirs, dsn = provenance
    actor = account(dsn)
    topology = Topology.load()
    app = build_celery(broker_url, topology)
    declare(app, topology)
    taken(app, topology)
    handlers = build_maintenance(
        dsn, str(dirs["backups"]), str(dirs["objects"]), os.environ.get("DSGEOREF_PG_BIN")
    )
    tasks = register_maintenance(app, topology, handlers)
    run, validate = deferred(registry, MaintenancePublisher(app, topology))
    return registry, app, topology, tasks, run, validate, actor


def test_backup_and_validation_run_on_the_maintenance_queue(maintenance):
    registry, app, topology, tasks, run, validate, actor = maintenance
    backup = registry.request(actor, None, "nightly")
    assert run(backup["id"])["state"] == "queued"  # the request does not run it
    (name, argument), *rest = taken(app, topology)
    assert rest == [] and name == "dsgeorref.provenance.backup"
    assert argument == str(backup["id"])
    assert tasks["backup"](argument) == "ran"
    assert tasks["backup"](argument) == "duplicate"  # redelivery
    with registry.uow() as store:
        assert store.get("backup_sets", {"id": backup["id"]})["state"] == "complete"

    check = registry.validation(actor, backup["id"])
    assert validate(check["id"])["state"] == "queued"
    ((name, argument),) = taken(app, topology)
    assert name == "dsgeorref.provenance.restore_validation"
    assert tasks["restore_validation"](argument) == "ran"
    assert tasks["restore_validation"](argument) == "duplicate"
    with registry.uow() as store:
        row = store.get("restore_validations", {"id": check["id"]})
    assert (row["state"], row["findings"]) == ("passed", [])


def test_transport_failure_settles_the_row(provenance):
    registry, _dirs, dsn = provenance
    actor = account(dsn)

    def down(operation, identifier):
        raise ConnectionError("broker unreachable")

    run, validate = deferred(registry, down)
    backup = registry.request(actor)
    failed = run(backup["id"])
    assert (failed["state"], failed["failure_reason"]) == ("failed", "dispatch:unavailable")
    check = registry.validation(actor, backup["id"])
    assert validate(check["id"])["state"] == "failed"


@pytest.mark.parametrize(
    "args,kwargs",
    ((("not-a-uuid",), {}), ((), {}), ((str(uuid.uuid4()), "x"), {}), ((7,), {}), ((), {"a": 1})),
)
def test_invalid_maintenance_message_is_rejected(args, kwargs):
    topology = Topology.load()
    app = build_celery("memory://", topology)
    tasks = register_maintenance(app, topology, {"backup": lambda identifier: "ran"})
    with pytest.raises(Reject) as rejected:
        tasks["backup"](*args, **kwargs)
    assert rejected.value.requeue is False


def test_unknown_operations_fail_closed():
    topology = Topology.load()
    app = build_celery("memory://", topology)
    with pytest.raises(ValueError):
        register_maintenance(app, topology, {"vacuum": lambda identifier: "ran"})
    with pytest.raises(ValueError):
        MaintenancePublisher(app, topology)("vacuum", uuid.uuid4())


def test_composition_switches_to_the_queue_only_with_a_broker(provenance):
    from dsgeorref.contexts.identity_access.adapters.local_identity import asgi
    from dsgeorref.contexts.job_orchestration.adapters.messaging import commands

    _registry, dirs, dsn = provenance
    assert asgi._maintenance(None) is None and asgi._maintenance("") is None
    assert isinstance(asgi._maintenance("memory://"), MaintenancePublisher)
    assert commands.maintenance(dsn, {}) == {}
    env = {
        "DSGEOREF_BACKUP_DIR": str(dirs["backups"]),
        "DSGEOREF_WORKSPACE_OBJECTS_DIR": str(dirs["objects"]),
    }
    assert set(commands.maintenance(dsn, env)) == {"backup", "restore_validation"}
