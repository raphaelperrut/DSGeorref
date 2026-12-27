"""EPIC-020 Lote 3: the CLI cannot drift from the OpenAPI contract (no database).

Both ways, for every command: each argument and option is a parameter or body field of
its operation, with the same bounds and choices; and each required parameter or body
field of the operation is reachable from the CLI. A new required field, a renamed
parameter or a changed limit in OpenAPI breaks this test before it breaks an operator.
"""

import pytest
import yaml
from conftest import ROOT
from dsgeorref.contexts.operator_experience.adapters.cli import main

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
CONTRACT = main.load_contract()
OPERATIONS = {
    op["operationId"]: op
    for methods in OPENAPI["paths"].values()
    for op in methods.values()
    if isinstance(op, dict) and "operationId" in op
}
# What each CLI name is in the API: ("param", name) or ("body", property).
NAMES = {
    "project_id": ("param", "projectId"),
    "job_id": ("param", "jobId"),
    "asset_id": ("param", "assetId"),
    "item_id": ("param", "itemId"),
    "root_id": ("param", "rootId"),
    "entry_id": ("body", "workspaceEntryId"),
    "--limit": ("param", "limit"),
    "--cursor": ("param", "cursor"),
    "--parent": ("param", "parentId"),
    "--after": ("param", "afterSequence"),
    "--revision": ("param", "If-Match"),
    "--idempotency-key": ("param", "Idempotency-Key"),
    "--name": ("body", "name"),
    "--description": ("body", "description"),
    "--defaults": ("body", "defaults"),
    "--kind": ("param", "kind"),
    "--sha256": ("body", "expectedSha256"),
    "--plan": ("body", "planId"),
    "--mode": ("body", "executionMode"),
    "priority": ("body", "priority"),
    "--share": ("body", "share"),
    "--max-stages": ("body", "maxStages"),
}
# CLI-only behaviour, not part of any request.
LOCAL = {"--follow", "--timeout"}
# Transport details the CLI does not expose: SSE resume and the cancellation reason,
# which the job model does not store (rest-sse.json).
NOT_EXPOSED = {"Last-Event-ID", "reason"}


def resolve(node):
    while "$ref" in node:
        kind, name = node["$ref"].rsplit("/", 2)[-2:]
        node = OPENAPI["components"][kind][name]
    return node


def request(operation):
    params = {p["name"]: p for p in map(resolve, operation.get("parameters", []))}
    body = operation.get("requestBody")
    schema = resolve(body["content"]["application/json"]["schema"]) if body else {}
    return params, schema.get("properties", {}), set(schema.get("required", []))


def schema_of(kind, name, params, properties):
    return resolve(params[name]["schema"] if kind == "param" else properties[name])


@pytest.mark.parametrize("command", sorted(CONTRACT["commands"]))
def test_epic_020_compat_every_cli_name_is_in_its_operation(command):
    spec = CONTRACT["commands"][command]
    params, properties, _required = request(OPERATIONS[spec["operation"]])
    for name in [*spec.get("arguments", []), *spec.get("options", [])]:
        if name in LOCAL:
            continue
        kind, api = NAMES[name]
        assert api in (params if kind == "param" else properties), (command, name)
        schema = schema_of(kind, api, params, properties)
        settings = main.OPTIONS.get(name, {}) | main.OVERRIDES.get((command, name), {})
        if "range" in settings and "minimum" in schema:
            low, high = settings["range"]
            assert (low, high) == (schema["minimum"], schema.get("maximum")), (command, name)
        if "choices" in settings:
            assert set(settings["choices"]) == set(schema["enum"]), (command, name)
        if name in main.CHOICES:  # a positional argument with fixed values
            assert set(main.CHOICES[name]) == set(schema["enum"]), (command, name)


@pytest.mark.parametrize("command", sorted(CONTRACT["commands"]))
def test_epic_020_compat_every_required_field_is_reachable(command):
    spec = CONTRACT["commands"][command]
    params, properties, required = request(OPERATIONS[spec["operation"]])
    given = {
        NAMES[n][1]
        for n in [*spec.get("arguments", []), *spec.get("options", [])]
        if n not in LOCAL
    }
    needed = {name for name, p in params.items() if p.get("required")} | required
    assert needed <= given, (command, needed - given)
    optional = (set(params) | set(properties)) - given - NOT_EXPOSED
    # Optional fields are exposed too: nothing of the API is unreachable by accident.
    assert not optional, (command, optional)
