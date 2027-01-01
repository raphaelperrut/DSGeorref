"""The installed server: installation, HTTPS address, first account (EPIC-113, ADR-079)."""

import asyncio
import io
import json
import os
import re
import ssl
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import psycopg
import pytest
from cryptography import x509
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref.contexts.operator_experience.adapters.cli import ops_server
from dsgeorref.contexts.operator_experience.adapters.cli.language import CATALOG, Messages
from dsgeorref.contexts.release_installation.adapters.server import (
    certificate,
    database,
    files,
    installing,
    models,
    serving,
)
from dsgeorref.contexts.release_installation.domain.server.config import SetupError, parse
from psycopg import sql

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/release_installation/servidor"
EXAMPLE = json.loads((CONTRACT / "examples/server-config.example.json").read_text("utf-8"))
PASSWORD = "uma senha de teste"
ORIGIN = "https://servidor-geo:8443"


def _run(options, action="server-setup", secrets=True, **changed):
    given = options.given | changed if action == "server-setup" else {}
    argv = ["ops", action, str(options.folder)]
    argv += [x for name, value in given.items() for x in (f"--{name}", str(value))]
    env = {ops_server.ADMIN_PASSWORD: PASSWORD,
           ops_server.POSTGRES_PASSWORD: options.postgres.password} if secrets else {}  # fmt: skip
    out, err = io.StringIO(), io.StringIO()
    code = cli.main([*argv, "--json"], env=env, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def _ask(app, method, path, body=None, host=b"servidor-geo:8443", **headers):
    """One request to the application, as the web server gives it."""
    sent, raw = [], json.dumps(body).encode() if body is not None else b""
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
             "method": method, "scheme": "https", "path": path, "raw_path": path.encode(),
             "query_string": b"", "root_path": "", "client": ("127.0.0.1", 1),
             "server": ("127.0.0.1", 8443),
             "headers": [(b"host", host), (b"content-type", b"application/json"),
                         *((k.replace("_", "-").encode(), v.encode())
                           for k, v in headers.items())]}  # fmt: skip

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    text = b"".join(m.get("body", b"") for m in sent[1:])
    return sent[0]["status"], {k.decode().lower(): v.decode() for k, v in sent[0]["headers"]}, text


def _login(app, user="admin", password=PASSWORD, origin=ORIGIN):
    return _ask(app, "POST", "/api/v1/auth/session", {"username": user, "password": password},
                origin=origin, sec_fetch_site="same-origin",
                idempotency_key=uuid.uuid4().hex)  # fmt: skip


@pytest.fixture
def clean_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("DSGEOREF_"):
            monkeypatch.delenv(name)
    before = dict(os.environ)
    yield
    for name in set(os.environ) - set(before):
        del os.environ[name]


@pytest.mark.usefixtures("clean_environment")
def test_an_installation_signs_in_its_administrator_and_nobody_else(options):
    code, out, said = _run(options)
    assert code == 0, said
    report = json.loads(out)
    assert report["address"] == ORIGIN and report["administrator_created"] is True
    assert "Instalado. Endereço: https://servidor-geo:8443" in said
    config, secrets = installing.installed(options.folder)
    jsonschema.validate(config.document(), json.loads(
        (CONTRACT / "server-config.schema.json").read_text("utf-8")))  # fmt: skip
    # no secret is shown, nor in the file that can be read
    shown = out + said + (options.folder / files.CONFIG).read_text("utf-8")
    recovery = (options.folder / files.RECOVERY).read_text("utf-8").split()[1]
    for hidden in (PASSWORD, recovery, *secrets.values()):
        assert hidden not in shown
    for name in (files.SECRETS, files.KEY, files.RECOVERY):
        assert (options.folder / name).stat().st_mode & 0o077 == 0, name

    app = serving.app(options.folder, config, secrets)
    status, headers, body = _login(app)
    assert status == 202, body
    cookie = headers["set-cookie"].split(";")[0]
    assert "Secure" in headers["set-cookie"] and "HttpOnly" in headers["set-cookie"]
    # a screen that refreshes is not mistaken for an attack
    seen = {_ask(app, "GET", "/api/v1/projects", cookie=cookie)[0] for _ in range(12)}
    assert seen == {200}
    assert _ask(app, "GET", "/api/v1/projects")[0] == 401
    assert _login(app, password="outra senha qualquer")[0] == 401
    assert _login(app, origin="https://outro-lugar")[0] != 202
    # nobody becomes the first administrator over the network
    again = {"username": "intruso", "password": PASSWORD, "displayName": "x"}
    browser = {"origin": ORIGIN, "sec_fetch_site": "same-origin"}
    key = uuid.uuid4().hex
    refused = _ask(app, "POST", "/api/v1/auth/bootstrap", again, idempotency_key=key, **browser)
    assert refused[0] != 202


@pytest.mark.usefixtures("clean_environment")
def test_run_again_it_goes_on_and_keeps_accounts_keys_and_certificate(options):
    assert _run(options)[0] == 0
    kept = {n: (options.folder / n).read_bytes() for n in
            (files.SECRETS, files.KEY, files.CERTIFICATE, files.RECOVERY)}  # fmt: skip
    # no password is needed any more, and another administrator is not made
    code, out, said = _run(options, secrets=False, administrator="outro")
    assert code == 0, said
    assert json.loads(out)["administrator_created"] is False and "continua como estava" in said
    assert kept == {n: (options.folder / n).read_bytes() for n in kept}
    # another address: another certificate, the same accounts
    code, out, _ = _run(options, secrets=False, host="10.0.0.7", language="en")
    assert code == 0 and json.loads(out)["address"] == "https://10.0.0.7:8443"
    assert certificate.days_left(options.folder, "10.0.0.7") is not None
    assert (options.folder / files.SECRETS).read_bytes() == kept[files.SECRETS]
    # it stopped before the account: the next run makes it
    config, secrets = installing.installed(options.folder)
    dsn = database.dsn(config.database, secrets["database_password"])
    with psycopg.connect(dsn) as c:
        c.execute("TRUNCATE identity.accounts CASCADE")
        c.execute("DELETE FROM identity.bootstrap")
        c.execute("INSERT INTO identity.bootstrap VALUES (true,'available',NULL,1)")
    code, out, _ = _run(options, "server-check")
    assert code == 3 and json.loads(out)["problems"] == ["administrator"]
    assert _run(options)[0] == 0 and _run(options, "server-check")[0] == 0


@pytest.mark.usefixtures("clean_environment")
def test_what_is_someone_elses_is_never_touched(options):
    postgres = options.postgres
    with psycopg.connect(postgres.dsn, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(postgres.name)))
    code, _, said = _run(options)
    assert code == 1 and "não criou. Nada foi alterado" in said
    with psycopg.connect(postgres.dsn) as c:
        made = c.execute("SELECT count(*) FROM pg_roles WHERE rolname = %s", (postgres.name,))
        assert made.fetchone() == (0,)
    # the answers stay: only the name of the database is given again
    options.given["database"] = f"{postgres.name}_b"
    try:
        code, _, said = _run(options)
        assert code == 0, said
        # and once it is made, a name typed by mistake does not start another
        assert _run(options, secrets=False, database="outro_nome")[0] == 0
        assert installing.installed(options.folder)[0].database.name == f"{postgres.name}_b"
    finally:
        with psycopg.connect(postgres.dsn, autocommit=True) as c:
            for kind in ("DATABASE", "ROLE"):
                name = sql.Identifier(f"{postgres.name}_b")
                c.execute(sql.SQL(f"DROP {kind} IF EXISTS {{}}").format(name))


@pytest.mark.usefixtures("clean_environment")
def test_a_database_of_a_newer_version_is_left_as_it_is(options):
    """EPIC-105 (REQ-SCM-001): the server does not turn on over what it does not know."""
    assert _run(options)[0] == 0
    config, secrets = installing.installed(options.folder)
    password = secrets["database_password"]
    assert database.unknown(config.database, password) == []
    for schema in database.MIGRATIONS:
        with psycopg.connect(database.dsn(config.database, password)) as c:
            table = sql.Identifier(schema, "alembic_version")
            (before,) = c.execute(sql.SQL("SELECT version_num FROM {}").format(table)).fetchone()
            c.execute(sql.SQL("UPDATE {} SET version_num = 'do_futuro'").format(table))
        assert database.unknown(config.database, password) == [schema]
        for action in ("server-run", "server-setup"):
            code, _, said = _run(options, action, secrets=False)
            assert code == 1 and "já foi usado por uma versão mais nova" in said, said
        with psycopg.connect(database.dsn(config.database, password)) as c:
            now = c.execute(sql.SQL("SELECT version_num FROM {}").format(table)).fetchall()
            assert now == [("do_futuro",)]
            c.execute(sql.SQL("UPDATE {} SET version_num = %s").format(table), (before,))
    database.migrate(config.database, password)


@pytest.mark.usefixtures("clean_environment")
@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({"mosaic": "/nada/brasil.tif"}, "Não encontrado: /nada/brasil.tif"),
        ({"terrain": "mdt"}, "caminho completo"),
        ({"host": "https://servidor"}, "sem https://"),
        ({"port": 0}, "de 1 a 65535"),
        ({"administrator": "ad"}, "pelo menos 3 caracteres"),
        ({"postgres-user": "ninguem"}, "O PostgreSQL não abriu"),
        ({"database": "Nome Ruim"}, "Nome de banco inválido"),
    ],
)
def test_a_wrong_answer_stops_with_the_reason_and_installs_nothing(options, changed, reason):
    code, out, said = _run(options, **changed)
    assert code == 1 and reason in said and out == ""
    assert not (options.folder / files.CERTIFICATE).exists()
    assert _run(options, "server-check")[0] in (1, 3)


def test_the_language_is_asked_first_and_the_password_twice(options, tmp_path, capsys):
    args = SimpleNamespace(
        folder=str(options.folder), json=False, postgres_user=options.postgres.user,
        **{k.replace("-", "_"): None for k in
           ("language", "host", "port", *ops_server.PATHS, "administrator")},
        postgres_port=options.postgres.port, database=options.postgres.name)  # fmt: skip
    pasted = [f'"{options.given[p]}"' for p in ops_server.PATHS]  # as Windows copies a path
    asked: list[str] = []
    typed = iter(["9", "2", "servidor-geo", "", *pasted[:2], "/nada/x.tif", *pasted[2:], ""])
    secret = iter(["curta", PASSWORD, "errei", PASSWORD, PASSWORD, options.postgres.password])

    def ask(question):
        asked.append(question)
        return next(typed)

    err = io.StringIO()
    before = dict(os.environ)
    code = ops_server.server("server-setup", args, {}, err, Messages("pt-BR"), io.StringIO(),
                             ask, lambda question: next(secret))  # fmt: skip
    for name in set(os.environ) - set(before):
        del os.environ[name]
    assert code == 0, err.getvalue()
    assert asked[0].startswith("Idioma / Language") and asked[1] == asked[0]
    assert asked[2].startswith("Name or IP") and "Installed. Address" in err.getvalue()
    told = capsys.readouterr().out
    assert "Not found: /nada/x.tif" in told and "The two passwords are different" in told
    assert "at least 12 characters" in told
    assert installing.installed(options.folder)[0].language == "en"


def test_only_one_address_and_the_page_in_the_language_chosen():
    config = parse(EXAMPLE)
    front = serving.Front(None, config)
    status, headers, body = _ask(front, "GET", "/")
    assert status == 200 and b'<html lang="pt-BR">' in body and headers["x-frame-options"] == "DENY"
    status, headers, _ = _ask(front, "GET", "/projetos", host=b"10.0.0.7:8443")
    assert (status, headers["location"]) == (307, f"{ORIGIN}/")
    assert _ask(front, "POST", "/")[0] == 405 and _ask(front, "GET", "/x.js")[0] == 404
    usual = EXAMPLE | {"address": {"host": "servidor-geo", "port": 443}}
    assert parse(usual).origin == "https://servidor-geo"


def test_the_certificate_is_for_the_address_and_says_when_it_ends(tmp_path):
    now = datetime(2027, 1, 1, tzinfo=UTC)
    certificate.make(tmp_path, "servidor-geo", now)
    assert certificate.days_left(tmp_path, "servidor-geo", now) == 3 * 365
    late = now + timedelta(days=3 * 365 + 5)
    assert (certificate.days_left(tmp_path, "servidor-geo", late) or 0) < 0
    assert certificate.days_left(tmp_path, "outro", now) is None
    made = x509.load_pem_x509_certificate((tmp_path / files.CERTIFICATE).read_bytes())
    names = made.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert names.get_values_for_type(x509.DNSName) == ["servidor-geo", "localhost"]
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(
        tmp_path / files.CERTIFICATE, tmp_path / files.KEY
    )
    certificate.make(tmp_path / "..", "10.0.0.7", now)
    (tmp_path / files.KEY).write_bytes((tmp_path / ".." / files.KEY).read_bytes())
    assert certificate.days_left(tmp_path, "servidor-geo", now) is None  # not its key


def test_the_configuration_follows_its_contract_and_nothing_is_guessed():
    jsonschema.validate(EXAMPLE, json.loads(
        (CONTRACT / "server-config.schema.json").read_text("utf-8")))  # fmt: skip
    assert parse(EXAMPLE).document() == EXAMPLE
    for wrong in (
        [], EXAMPLE | {"schema_version": "2.0.0"}, EXAMPLE | {"senha": "x"},
        EXAMPLE | {"language": "es"}, EXAMPLE | {"paths": {}},
        EXAMPLE | {"address": {"host": "a b", "port": 1}},
        EXAMPLE | {"address": {"host": "a", "port": True}},
        EXAMPLE | {"database": EXAMPLE["database"] | {"host": "10.0.0.9"}},
    ):  # fmt: skip
        with pytest.raises(SetupError):
            parse(wrong)


def test_every_reason_and_question_has_its_words_in_both_languages():
    source = "".join(
        p.read_text("utf-8")
        for p in (ROOT / "src/backend/dsgeorref/contexts/release_installation").rglob("*.py")
    )
    codes = set(re.findall(r'SetupError\(\s*"([a-z_]+)"', source))
    codes |= set(re.findall(r'raise SetupError\(code|_text\([^)]*, "([a-z_]+)"\)', source)) - {""}
    steps = {"paths", "database", "certificate", "administrator", "administrator_kept"}
    steps |= {f"{done}_{model}" for done in ("bringing", "brought") for model in models.MODELS}
    keys = {f"server.error_{c}" for c in codes} | {f"server.step_{s}" for s in steps}
    keys |= {f"ask.server_{p.replace('-', '_')}" for p in ops_server.PATHS}
    assert len(codes) > 15
    for key in keys:
        assert set(CATALOG["messages"][key]) == {"en", "pt-BR"}, key


# What the Python of Windows does not have. The first installation of the Owner (2026-12-26)
# stopped at os.sysconf, which a shorter list had left out.
WINDOWS = """
import getpass, os, signal, subprocess, sys, tempfile, uuid
import asyncio, multiprocessing.util  # the standard library picks its own names first
for name in (
    "O_CLOEXEC O_DIRECTORY O_NOCTTY O_NOFOLLOW O_NONBLOCK O_SYNC WEXITSTATUS WIFEXITED"
    " WIFSIGNALED WNOHANG chown chroot confstr fchdir fchown fork forkpty getegid geteuid getgid"
    " getgroups getloadavg getpgid getpgrp getpriority getsid getuid killpg lchown major minor"
    " mkfifo mknod nice openpty posix_fadvise posix_fallocate posix_spawn pread pwrite"
    " register_at_fork sched_getaffinity sched_yield sendfile setpgid setsid setuid"
    " sync sysconf sysconf_names uname wait wait3 wait4 waitid"
).split():
    if hasattr(os, name): delattr(os, name)
os.supports_dir_fd = set()
for name in "SIGALRM SIGHUP SIGKILL SIGPIPE SIGQUIT SIGUSR1 SIGUSR2 alarm setitimer".split():
    delattr(signal, name)
for name in ("fcntl", "resource", "pwd", "grp", "termios", "syslog"): sys.modules[name] = None
from pathlib import Path
from dsgeorref.contexts.operator_experience.adapters.cli.main import main
from dsgeorref.contexts.release_installation.adapters.server import installing, serving
assert main(sys.argv[2:]) == 0
folder = Path(sys.argv[1])
serving.app(folder, *installing.installed(folder))
print("ligou")
"""


@pytest.mark.usefixtures("clean_environment")
def test_it_installs_and_starts_without_what_windows_does_not_have(options):
    argv = ["ops", "server-setup", str(options.folder)]
    argv += [x for name, value in options.given.items() for x in (f"--{name}", str(value))]
    done = subprocess.run(
        [sys.executable, "-c", WINDOWS, str(options.folder), *argv],
        capture_output=True, text=True, check=False, cwd=ROOT,
        env=os.environ | {"PYTHONPATH": "src/backend:src/geo:src/ai",
                          ops_server.ADMIN_PASSWORD: PASSWORD,
                          ops_server.POSTGRES_PASSWORD: options.postgres.password},
    )  # fmt: skip
    assert done.stdout == "ligou\n", done.stderr[-2000:]


def test_the_commands_for_the_owner_call_only_what_exists():
    from dsgeorref.contexts.operator_experience.adapters.cli.ops import COMMANDS

    for name in (
        "instalar.ps1",
        "iniciar.ps1",
        "recuperar.ps1",
        "importar-lote.ps1",
        "guardar-cenas.ps1",
    ):
        text = (ROOT / "infra/server" / name).read_text("utf-8")
        for command in re.findall(r'(?:ops |")(server-[a-z]+)', text):
            assert command in COMMANDS
        for path in re.findall(r"infra\\server\\([a-z0-9.-]+)", text):
            assert (ROOT / "infra/server" / path).is_file(), path


@pytest.mark.usefixtures("clean_environment")
def test_the_server_refuses_development_profiles_and_a_distant_database(
    options, tmp_path, monkeypatch
):
    from dsgeorref.contexts.identity_access.adapters.local_identity.server import create_server_app

    assert _run(options)[0] == 0
    config, secrets = installing.installed(options.folder)
    right = serving.environment(options.folder, config, secrets)
    trial = tmp_path / "ensaio.json"
    security = json.loads(serving.SECURITY.read_text("utf-8"))
    trial.write_text(json.dumps(security | {"version": "development-1", "approved": False}))
    throttle = tmp_path / "tentativas.json"
    given = json.loads(serving.THROTTLE.read_text("utf-8"))
    throttle.write_text(json.dumps(given | {"version": "development-1"}))
    far = right["DSGEOREF_IDENTITY_DSN"].replace("127.0.0.1", "10.0.0.9")
    for wrong in (
        {"DSGEOREF_IDENTITY_MODE": "development"},
        {"DSGEOREF_IDENTITY_SECURITY_PROFILE": str(trial)},
        {"DSGEOREF_IDENTITY_THROTTLE_PROFILE": str(throttle)},
        {"DSGEOREF_IDENTITY_ORIGIN": "http://servidor-geo:8443"},
        {"DSGEOREF_IDENTITY_DSN": far},
    ):
        for name, value in (right | wrong).items():
            monkeypatch.setenv(name, value)
        with pytest.raises(RuntimeError) as refused:
            create_server_app()
        assert secrets["database_password"] not in str(refused.value)
