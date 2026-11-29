"""STORY-0248 (#148): denial bursts in the audit trail raise alerts; the monitor fails closed."""

import json
import uuid

import psycopg
import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.operations_audit.adapters.security import denial_monitor
from dsgeorref.contexts.operations_audit.application.security.denial_bursts import (
    Rules,
    RulesError,
    evaluate,
)
from dsgeorref.contexts.project_workspace.domain.catalog.model import CatalogError, encode_entry


def rules_file(tmp_path, **thresholds):
    document = json.loads(denial_monitor.RULES.read_text(encoding="utf-8"))
    for rule in document["rules"]:
        rule["threshold"] = thresholds.get(rule["name"], rule["threshold"])
    path = tmp_path / "rules.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def probe(world, attempts):
    """A caller without a role tries to register assets in someone else's project."""
    project = world.runtime.projects.create(
        world.credential("admin"), f"alvo-{uuid.uuid4().hex[:12]}", "Alvo"
    )
    entry = encode_entry(world.root_id, "lote/cena.tif")
    for attempt in range(attempts):
        with pytest.raises((Denied, CatalogError)):
            world.runtime.workspace.register(
                world.credential("estranho"),
                project["id"],
                f"probe-key-{attempt:010d}",
                entry,
                None,
            )
    return project["id"]


def test_denial_bursts_raise_alerts_from_the_audit_trail(world, tmp_path, capsys):
    target = probe(world, 6)
    env = {"DSGEOREF_IDENTITY_DSN": world.dsn}
    quiet = rules_file(tmp_path, resource_probe=7, operation_probe=7, denial_flood=1000)
    assert denial_monitor.main(env, quiet) == 0
    assert capsys.readouterr().out == ""

    noisy = rules_file(tmp_path, resource_probe=6, operation_probe=6)
    assert denial_monitor.main(env, noisy) == 2
    alerts = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    by_rule = {alert["rule"]: alert for alert in alerts}
    assert by_rule["resource_probe"]["key"] == {"target": str(target)}
    assert by_rule["resource_probe"]["denials"] == 6
    assert by_rule["operation_probe"]["key"]["action"] == "asset:create"
    # Only codes and identifiers: no credential material reaches the alert stream.
    text = json.dumps(alerts)
    assert world.sessions["estranho"].secret not in text and world.dsn not in text


def test_denials_outside_the_window_do_not_count(world, tmp_path, capsys):
    target = uuid.uuid4()
    with psycopg.connect(world.dsn) as connection:
        for _ in range(30):
            connection.execute(
                "INSERT INTO identity.observations VALUES (%s,NULL,'asset:create',%s,'DENIED',"
                "'p',%s,clock_timestamp() - interval '1 hour','forbidden')",
                (uuid.uuid4(), target, uuid.uuid4()),
            )
    env = {"DSGEOREF_IDENTITY_DSN": world.dsn}
    assert denial_monitor.main(env, rules_file(tmp_path, resource_probe=1)) == 0
    assert str(target) not in capsys.readouterr().out


@pytest.mark.parametrize(
    "change",
    (
        {"version": "2.0.0"},
        {"window_seconds": 10},
        {"window_seconds": "300"},
        {"rules": []},
        {"rules": [{"name": "x", "key": ["ip"], "threshold": 1, "severity": "warning"}]},
        {"rules": [{"name": "x", "key": [], "threshold": 0, "severity": "warning"}]},
        {"rules": [{"name": "x", "key": [], "threshold": 1, "severity": "info"}]},
        {"rules": [{"name": "x", "key": [], "threshold": 1}]},
    ),
)
def test_untrusted_rules_fail_closed(tmp_path, change, capsys):
    document = {**json.loads(denial_monitor.RULES.read_text(encoding="utf-8")), **change}
    with pytest.raises(RulesError):
        Rules.load(document)
    path = tmp_path / "rules.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    assert denial_monitor.main({"DSGEOREF_IDENTITY_DSN": "dbname=unused"}, path) == 1


def test_monitor_fails_closed_without_leaking_connection_details(capsys):
    secret = "monitor-secret-password"
    dsn = f"postgresql://monitor:{secret}@127.0.0.1:1/absent"
    assert denial_monitor.main({"DSGEOREF_IDENTITY_DSN": dsn}) == 1
    assert denial_monitor.main({}) == 1
    captured = capsys.readouterr()
    assert secret not in captured.err + captured.out and captured.out == ""


def test_published_rules_cover_every_key():
    rules = Rules.load(json.loads(denial_monitor.RULES.read_text(encoding="utf-8")))
    assert rules.window_seconds == 300
    assert {field for rule in rules.rules for field in rule.key} == {
        "action",
        "reason",
        "target",
        "actor",
    }
    flood = [{"action": "a", "reason": "r", "target": None, "actor": None, "denials": 500}]
    assert evaluate(flood, rules)[0]["rule"] == "denial_flood"
