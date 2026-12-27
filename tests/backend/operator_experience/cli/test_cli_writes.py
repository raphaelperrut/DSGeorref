"""EPIC-020 Lote 2: commands that change state, following a job and `ops` (REQ-FS1-009).

The commands run the REST commands of the same core: their `--json` validates against
the REST success schema, a repeated --idempotency-key replays the first outcome, and the
role still decides. `jobs wait` leaves with the code of the final state, `events
--follow` prints each event once until the job ends; both read the persisted sequence.
"""

import json
import uuid

import pytest
import yaml
from conftest import ROOT, token
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine
from dsgeorref.contexts.operator_experience.adapters.cli.watch import Clock
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
CLI = json.loads(
    (
        ROOT / "contracts/contexts/operator_experience/cli/"
        "cli-estavel-para-projetos-ingestao-jobs-e-resultados/cli.json"
    ).read_text(encoding="utf-8")
)
ALL = sorted({command["permission"] for command in CLI["commands"].values()})
VIEWER = ["project:read", "job:read", "job:cancel", "job_event:list"]


def validate(name, document):
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


@pytest.fixture
def owner(api):
    project = api.project(leitor="viewer")
    return {"project": str(project), "token": token(api, "admin", ALL)}


def job(api, project, units=1):
    response = api.create("admin", uuid.UUID(project), units=units)
    assert response.status_code == 201, response.body
    return response.json()["data"]["jobId"]


def finish(api, outcomes):
    """Run the direct units in order: True succeeds, False fails permanently."""
    engine = build_engine(api.env.dsn, "cli-tests")
    for success in outcomes:
        lease = engine.acquire()
        assert lease is not None
        if success:
            engine.succeed(lease, f"artifacts://{lease.unit_id}")
        else:
            engine.fail(lease, "permanent", "bad_input")


class StepClock(Clock):
    """Each sleep runs one step of the world, so following is deterministic."""

    def __init__(self, steps=()):
        self.steps, self.t = list(steps), 0.0
        super().__init__(now=lambda: self.t, sleep=self.tick)

    def tick(self, seconds):
        self.t += seconds
        if self.steps:
            self.steps.pop(0)()


def test_epic_020_dominio_projects_create_and_update_with_replay(cli, owner):
    key = f"cli-test-{uuid.uuid4().hex}"
    first = cli(
        "projects",
        "create",
        "--name",
        "Acervo",
        "--description",
        "Fotos 1960",
        "--idempotency-key",
        key,
        "--json",
        token=owner["token"],
    )
    assert first.code == 0, first.err
    validate("PostProjectsResponse", first.json())
    again = cli(
        "projects",
        "create",
        "--name",
        "Acervo",
        "--description",
        "Fotos 1960",
        "--idempotency-key",
        key,
        "--json",
        token=owner["token"],
    )
    assert again.json()["data"]["projectId"] == first.json()["data"]["projectId"]  # replayed
    other = cli(
        "projects", "create", "--name", "Outro", "--idempotency-key", key, token=owner["token"]
    )
    assert other.code == 6  # same key, different body: conflict
    project, revision = first.json()["data"]["projectId"], first.json()["data"]["revision"]
    stale = cli(
        "projects",
        "update",
        project,
        "--revision",
        str(revision + 5),
        "--name",
        "X",
        token=owner["token"],
    )
    assert stale.code == 6  # precondition_failed: the project changed since it was read
    updated = cli(
        "projects",
        "update",
        project,
        "--revision",
        str(revision),
        "--name",
        "Novo",
        "--json",
        token=owner["token"],
    )
    assert updated.code == 0, updated.err
    validate("PatchProjectsProjectidResponse", updated.json())
    assert updated.json()["data"]["name"] == "Novo"
    assert updated.json()["data"]["description"] == "Fotos 1960"  # only what was given changes
    assert cli("projects", "update", project, "--name", "Y", token=owner["token"]).code == 2


def test_epic_020_dominio_assets_add_ingests_a_workspace_entry(api, cli, owner):
    root = str(api.env.root_id)
    folder = cli("workspace", "ls", root, "--json", token=owner["token"]).json()["items"][0]
    files = cli(
        "workspace", "ls", root, "--parent", folder["entryId"], "--json", token=owner["token"]
    ).json()["items"]
    entry = files[0]["entryId"]
    wrong = cli(
        "assets", "add", owner["project"], entry, "--sha256", "0" * 64, token=owner["token"]
    )
    assert wrong.code == 6  # hash_mismatch: refused, nothing registered
    added = cli("assets", "add", owner["project"], entry, "--json", token=owner["token"])
    assert added.code == 0, added.err
    validate("PostProjectsProjectidAssetsResponse", added.json())
    asset = added.json()["data"]
    assert asset["state"] == "ready" and len(asset["sha256"]) == 64
    shown = cli("assets", "show", asset["assetId"], "--json", token=owner["token"])
    assert shown.json()["data"] == asset


def test_epic_020_dominio_jobs_create_needs_the_plan_authority(api, cli, owner):
    from dsgeorref.contexts.processing_plan.adapters.api.migration import migrate

    migrate(api.env.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    plan = str(api.plans.add(uuid.UUID(owner["project"]), 2))
    refused = cli("jobs", "create", owner["project"], "--plan", plan, token=owner["token"])
    assert refused.code == 5  # by default the plans are BC-004's (#285): this one is not
    created = cli(
        "jobs",
        "create",
        owner["project"],
        "--plan",
        plan,
        "--mode",
        "direct",
        "--json",
        token=owner["token"],
        plans=api.plans,
    )
    assert created.code == 0, created.err
    validate("PostProjectsProjectidJobsResponse", created.json())
    assert created.json()["data"]["state"] == "queued"


def test_epic_020_dominio_pause_resume_cancel_and_cancel_one_image(api, cli, owner):
    job_id = job(api, owner["project"], units=2)
    for command, schema in (
        ("pause", "PostJobsJobidPauseResponse"),
        ("resume", "PostJobsJobidResumeResponse"),
    ):
        result = cli("jobs", command, job_id, "--json", token=owner["token"])
        assert result.code == 0, (command, result.err)
        validate(schema, result.json())
    items = cli("jobs", "items", job_id, "--json", token=owner["token"]).json()["items"]
    one = cli("jobs", "cancel-item", job_id, items[0]["itemId"], "--json", token=owner["token"])
    assert one.code == 0, one.err
    validate("PostJobsJobidItemsItemidCancelResponse", one.json())
    assert one.json()["data"]["state"] == "cancelled"  # no stage running: ended at once
    cancelled = cli("jobs", "cancel", job_id, "--json", token=owner["token"])
    validate("PostJobsJobidCancelResponse", cancelled.json())
    shown = cli("jobs", "show", job_id, "--json", token=owner["token"]).json()["data"]
    assert shown["state"] == "cancelled"


def test_epic_020_seguranca_a_viewer_token_cannot_cancel(api, cli, owner):
    job_id = job(api, owner["project"])
    viewer = token(api, "leitor", VIEWER)
    result = cli("jobs", "cancel", job_id, token=viewer)
    assert result.code == 4 and "proibido" in result.err
    shown = cli("jobs", "show", job_id, "--json", token=owner["token"]).json()["data"]
    assert shown["state"] == "queued"


@pytest.mark.parametrize(
    ("outcomes", "units", "state", "code"),
    (([True], 1, "succeeded", 0), ([True, False], 2, "partial", 10), ([False], 1, "failed", 11)),
)
def test_epic_020_dominio_jobs_wait_leaves_with_the_final_state(
    api, cli, owner, outcomes, units, state, code
):
    job_id = job(api, owner["project"], units=units)
    clock = StepClock([lambda: finish(api, outcomes)])
    result = cli("jobs", "wait", job_id, token=owner["token"], clock=clock)
    assert result.code == code, result.err
    assert result.out.strip() == state
    assert "job queued: 0%" in result.err  # progress goes to stderr


def test_epic_020_dominio_jobs_wait_on_cancel_timeout_and_interrupt(api, cli, owner):
    job_id = job(api, owner["project"])
    timeout = cli(
        "jobs",
        "wait",
        job_id,
        "--timeout",
        "3",
        "--lang",
        "en",
        token=owner["token"],
        clock=StepClock(),
    )
    assert timeout.code == 13 and "gave up after 3 s" in timeout.err

    def interrupt():
        raise KeyboardInterrupt

    stopped = cli("jobs", "wait", job_id, token=owner["token"], clock=StepClock([interrupt]))
    assert stopped.code == 130 and "nada foi cancelado" in stopped.err
    assert cli("jobs", "cancel", job_id, token=owner["token"]).code == 0
    ended = cli("jobs", "wait", job_id, "--json", token=owner["token"], clock=StepClock())
    assert ended.code == 12
    validate("GetJobsJobidResponse", ended.json())


def test_epic_020_dominio_events_follow_prints_each_event_once_until_the_end(api, cli, owner):
    job_id = job(api, owner["project"], units=2)
    clock = StepClock([lambda: finish(api, [True]), lambda: finish(api, [True])])
    followed = cli(
        "jobs", "events", job_id, "--follow", "--json", token=owner["token"], clock=clock
    )
    assert followed.code == 0, followed.err
    events = [json.loads(line) for line in followed.out.splitlines()]
    for event in events:
        validate("JobEvent", event)
    sequences = [event["sequence"] for event in events]
    assert sequences == sorted(set(sequences)) and sequences[0] == 1
    listed = cli("jobs", "events", job_id, "--limit", "500", "--json", token=owner["token"])
    assert [e["sequence"] for e in listed.json()["items"]] == sequences  # nothing missed
    later = cli(
        "jobs",
        "events",
        job_id,
        "--follow",
        "--after",
        str(sequences[-2]),
        token=owner["token"],
        clock=StepClock(),
    )
    assert [line.split("\t")[0] for line in later.out.splitlines()] == [str(sequences[-1])]


def test_epic_020_dominio_events_follow_times_out_on_a_live_job(api, cli, owner):
    job_id = job(api, owner["project"])
    result = cli(
        "jobs",
        "events",
        job_id,
        "--follow",
        "--timeout",
        "2",
        token=owner["token"],
        clock=StepClock(),
    )
    assert result.code == 13


def test_epic_020_dominio_a_repeated_key_on_a_job_command_replays(api, cli, owner):
    job_id = job(api, owner["project"])
    key = f"cli-pause-{uuid.uuid4().hex}"
    first = cli("jobs", "pause", job_id, "--idempotency-key", key, "--json", token=owner["token"])
    again = cli("jobs", "pause", job_id, "--idempotency-key", key, "--json", token=owner["token"])
    assert first.code == again.code == 0
    assert first.json() == again.json()
    assert (
        cli("jobs", "pause", job_id, "--idempotency-key", "short", token=owner["token"]).code == 2
    )


def test_epic_020_dominio_ops_run_the_instance_processes(api, cli, monkeypatch):
    monkeypatch.delenv("DSGEOREF_JOBS_DSN", raising=False)
    missing = cli("ops", "reconcile", "--lang", "en")
    assert missing.code == 1 and "configuration" in missing.err
    ok = cli("ops", "reconcile", DSGEOREF_JOBS_DSN=api.env.dsn)  # the BC-010 invariants
    assert ok.code == 0, ok.err
    helped = cli("ops", "--help", "--lang", "en")
    assert helped.code == 0 and "run the hardware preflight" in helped.out


def test_epic_020_dominio_follow_reads_every_page_of_an_ended_job():
    """Unit test with a stub source: pages of one event, the job already ended."""
    import io
    from types import SimpleNamespace

    from dsgeorref.contexts.operator_experience.adapters.cli.watch import follow

    rows = [
        {
            "id": uuid.uuid4(),
            "job_id": uuid.uuid4(),
            "sequence": n,
            "type": "T",
            "occurred_at": __import__("datetime").datetime(2026, 11, 29),
            "payload": {},
        }
        for n in (1, 2, 3)
    ]

    def source(after):
        return "succeeded", [r for r in rows if r["sequence"] > after][:1]

    jobs = SimpleNamespace(
        surface=SimpleNamespace(follow=lambda credential, job_id: source),
        profile=SimpleNamespace(poll_interval=1),
    )
    session = SimpleNamespace(context=lambda module: jobs, credential=None)
    out = io.StringIO()
    args = SimpleNamespace(job_id=uuid.uuid4(), after=0, timeout=None)
    assert follow(session, args, out, False, StepClock()) == 0
    assert [line.split("\t")[0] for line in out.getvalue().splitlines()] == ["1", "2", "3"]


def test_epic_067_dominio_pause_and_resume_one_image(api, cli, owner):
    job_id = job(api, owner["project"], units=2)
    items = cli("jobs", "items", job_id, "--json", token=owner["token"]).json()["items"]
    target = items[0]["itemId"]
    paused = cli("jobs", "pause-item", job_id, target, "--json", token=owner["token"])
    assert paused.code == 0, paused.err
    validate("PostJobsJobidItemsItemidPauseResponse", paused.json())
    assert paused.json()["data"]["operationId"] == target
    listed = cli("jobs", "items", job_id, token=owner["token"])
    header, first = listed.out.splitlines()[:2]
    assert "paused" in header.split("\t")
    assert first.split("\t")[header.split("\t").index("paused")] == "true"
    again = cli("jobs", "pause-item", job_id, target, token=owner["token"])
    assert again.code != 0  # already paused: conflict
    resumed = cli("jobs", "resume-item", job_id, target, "--json", token=owner["token"])
    assert resumed.code == 0, resumed.err
    validate("PostJobsJobidItemsItemidResumeResponse", resumed.json())
    after = cli("jobs", "items", job_id, "--json", token=owner["token"]).json()["items"]
    assert after[0]["paused"] is False


def test_epic_068_dominio_an_administrator_sets_the_priority(api, cli, owner):
    job_id = job(api, owner["project"])
    changed = cli("jobs", "priority", job_id, "high", "--json", token=owner["token"])
    assert changed.code == 0, changed.err
    validate("PostJobsJobidPriorityResponse", changed.json())
    shown = cli("jobs", "show", job_id, "--json", token=owner["token"]).json()["data"]
    assert shown["priority"] == "high"
    again = cli("jobs", "priority", job_id, "high", token=owner["token"])
    assert again.code != 0  # already high: conflict
    invalid = cli("jobs", "priority", job_id, "urgent", token=owner["token"])
    assert invalid.code == 2  # refused by the parser, nothing sent


def test_epic_068_seguranca_only_an_administrator_sets_the_priority(api, cli, owner):
    job_id = job(api, owner["project"])
    viewer = token(api, "leitor", VIEWER)
    result = cli("jobs", "priority", job_id, "low", token=viewer)
    assert result.code == 4 and "proibido" in result.err
    shown = cli("jobs", "show", job_id, "--json", token=owner["token"]).json()["data"]
    assert shown["priority"] == "normal"


def test_epic_068_dominio_an_administrator_sets_a_project_quota(api, cli, owner):
    project = owner["project"]
    changed = cli(
        "admin",
        "set-quota",
        project,
        "--share",
        "0.3",
        "--max-stages",
        "2",
        "--json",
        token=owner["token"],
    )
    assert changed.code == 0, changed.err
    validate("PutAdminProjectsProjectidQuotaResponse", changed.json())
    shown = cli("admin", "quota", project, "--json", token=owner["token"]).json()["data"]
    assert (shown["share"], shown["maxStages"], shown["revision"]) == (0.3, 2, 1)
    invalid = cli("admin", "set-quota", project, "--max-stages", "0", token=owner["token"])
    assert invalid.code == 2  # refused by the parser, nothing sent
    cleared = cli("admin", "set-quota", project, "--json", token=owner["token"]).json()["data"]
    assert cleared["maxStages"] is None and cleared["revision"] == 2


def test_epic_068_seguranca_only_an_administrator_sets_a_quota(api, cli, owner):
    viewer = token(api, "leitor", VIEWER)
    result = cli("admin", "set-quota", owner["project"], "--max-stages", "1", token=viewer)
    assert result.code == 4 and "proibido" in result.err
    shown = cli("admin", "quota", owner["project"], "--json", token=owner["token"]).json()
    assert shown["data"]["revision"] == 0


def test_epic_069_dominio_a_viewer_reads_the_timeline_not_the_metrics(api, cli, owner):
    job_id = job(api, owner["project"], units=2)
    finish(api, [True, True])
    viewer = token(api, "leitor", VIEWER)
    shown = cli("jobs", "attempts", job_id, "--json", token=viewer)
    assert shown.code == 0, shown.err
    validate("GetJobsJobidAttemptsResponse", shown.json())
    assert [a["state"] for a in shown.json()["items"]] == ["succeeded", "succeeded"]
    text = cli("jobs", "attempts", job_id, token=viewer).out.splitlines()
    assert text[0].split("\t") == [
        "number",
        "itemKey",
        "stage",
        "state",
        "priority",
        "durationSeconds",
    ]
    refused = cli("admin", "metrics", token=viewer)
    assert refused.code == 4 and "proibido" in refused.err
    metrics = cli("admin", "metrics", "--json", token=owner["token"])
    assert metrics.code == 0, metrics.err
    validate("GetAdminSchedulerMetricsResponse", metrics.json())


def test_epic_069_dominio_a_viewer_reads_the_progress(api, cli, owner):
    job_id = job(api, owner["project"], units=2)
    viewer = token(api, "leitor", VIEWER)
    shown = cli("jobs", "progress", job_id, "--json", token=viewer)
    assert shown.code == 0, shown.err
    validate("GetJobsJobidProgressResponse", shown.json())
    assert shown.json()["data"]["eta"]["state"] == "unknown"


def test_epic_069_dominio_only_an_administrator_reads_the_slos(api, cli, owner):
    shown = cli("admin", "slos", "--json", token=owner["token"])
    assert shown.code == 0, shown.err
    validate("GetAdminSchedulerSlosResponse", shown.json())
    viewer = token(api, "leitor", VIEWER)
    refused = cli("admin", "slos", token=viewer)
    assert refused.code == 4 and "proibido" in refused.err


def test_epic_069_dominio_the_diagnosis_follows_the_role(api, cli, owner):
    job_id = job(api, owner["project"], units=2)
    viewer = token(api, "leitor", VIEWER)
    seen = cli("jobs", "diagnose", job_id, "--json", token=viewer)
    assert seen.code == 0, seen.err
    validate("GetJobsJobidDiagnosisResponse", seen.json())
    assert seen.json()["data"]["actions"] == []
    admin = cli("jobs", "diagnose", job_id, "--json", token=owner["token"]).json()["data"]
    assert [a["action"] for a in admin["actions"]] == ["cancel", "priority", "quota"]


def test_a_project_says_what_its_photos_are(cli, owner):
    made = cli("projects", "create", "--name", "Voo", "--defaults", "ast10,2.54,1960", "--json",
               token=owner["token"])  # fmt: skip
    assert made.code == 0, made.err
    assert made.json()["data"]["defaults"] == {
        "photoType": "ast10",
        "gsdMeters": 2.54,
        "decade": 1960,
    }
    for wrong in ("ast10,2.54", "ast10,x,1960", "ast10,2.54,1965"):
        refused = cli("projects", "create", "--name", "Voo", "--defaults", wrong,
                      token=owner["token"])  # fmt: skip
        assert refused.code != 0, wrong
