"""The installed server as people use it: screens, accounts (EPIC-031) and lots (EPIC-113)."""

import base64
import http.client
import json
import os
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from dsgeorref.contexts.release_installation.adapters.server import database, files, installing
from psycopg.conninfo import make_conninfo

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
PASSWORD = "uma senha de teste"
OTHER = "uma senha bem nova"
FRONTEND = ROOT / "src/frontend"
# One transparent pixel, in the place of who installs the crest.
CREST = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGBgAAAABQABpfZFQAAAAABJRU5ErkJggg=="
)


class Person:
    """One browser: its cookie, and the token of the session it signed in with."""

    def __init__(self, server):
        self.server, self.cookie, self.csrf = server, "", ""

    def ask(self, method, path, body=None, **headers):
        server = self.server
        trusted = ssl.create_default_context(cafile=server.folder / files.CERTIFICATE)
        connection = http.client.HTTPSConnection("localhost", server.port, context=trusted)
        given = {"Origin": server.origin, "Sec-Fetch-Site": "same-origin", "Cookie": self.cookie,
                 "Content-Type": "application/json", "X-CSRF-Token": self.csrf,
                 "Idempotency-Key": uuid.uuid4().hex} | headers  # fmt: skip
        text = json.dumps(body) if body is not None else None
        connection.request(method, path, text, {k: v for k, v in given.items() if v})
        answer = connection.getresponse()
        raw = answer.read()
        connection.close()
        kind = answer.headers.get("content-type", "")
        return answer.status, json.loads(raw) if "json" in kind else raw, answer.headers

    def api(self, method, path, body=None, **headers):
        return self.ask(method, "/api/v1" + path, body, **headers)[:2]

    def sign_in(self, user, password):
        status, body, headers = self.ask(
            "POST", "/api/v1/auth/session", {"username": user, "password": password}
        )
        if status == 202:
            self.cookie, self.csrf = headers["set-cookie"].split(";")[0], body["data"]["csrfToken"]
        return status

    def change(self, current, new, **headers):
        body = {"currentPassword": current, "newPassword": new}
        return self.api("PUT", "/auth/password", body, **headers)

    def wait(self, path, check, seconds=60):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            data = self.api("GET", path)[1]["data"]
            if check(data):
                return data
            time.sleep(0.3)
        raise AssertionError(data)


def _command(server, action, *more, typed=None):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("DSGEOREF_")} | {
        "PYTHONPATH": "src/backend:src/geo:src/ai",
        "DSGEOREF_SETUP_ADMIN_PASSWORD": server.password,
        "DSGEOREF_SETUP_POSTGRES_PASSWORD": server.postgres.password,
    }
    argv = [sys.executable, "-m", "dsgeorref", "ops", action, str(server.folder), *more]
    if action == "server-run":
        return subprocess.Popen(argv, cwd=ROOT, env=environment, stderr=subprocess.PIPE)
    return subprocess.run(
        argv, cwd=ROOT, env=environment, input=typed, text=True, capture_output=True, check=False
    )


@pytest.fixture
def server(options):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    made = SimpleNamespace(folder=options.folder, port=port, origin=f"https://localhost:{port}",
                           postgres=options.postgres, password=PASSWORD,
                           given=options.given)  # fmt: skip
    given = options.given | {"host": "localhost", "port": port}
    more = [x for name, value in given.items() for x in (f"--{name}", str(value))]
    done = _command(made, "server-setup", *more)
    assert done.returncode == 0, done.stderr
    (options.folder / "brasao.png").write_bytes(CREST)
    running = _command(made, "server-run")
    try:
        for _ in range(100):
            assert running.poll() is None, running.stderr.read().decode()
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.2)
        made.process = running
        yield made
    finally:
        running.terminate()
        running.wait(10)


def _photos(folder, many):
    """Small photos with a real header: the server reads their size to say if the lot fits."""
    folder.mkdir(parents=True, exist_ok=True)
    pixel = b"\x01"
    tags = [(256, 3, 1), (257, 3, 1), (258, 3, 8), (259, 3, 1), (262, 3, 1), (273, 4, 122),
            (277, 3, 1), (278, 3, 1), (279, 4, 1)]  # fmt: skip
    entries = b"".join(struct.pack("<HHLL", tag, kind, 1, value) for tag, kind, value in tags)
    head = b"II*\0" + struct.pack("<LH", 8, len(tags)) + entries + b"\0" * 4
    for k in range(many):
        (folder / f"f{k}.tif").write_bytes(head + pixel)


def test_a_person_uses_the_screens_from_the_first_sign_in_to_the_last(server, tmp_path):
    """REQ-EPIC-031 (generated_client_component_accessibility_e2e): with the client made from the
    OpenAPI, every control found by its role and name, in a real browser."""
    if not (FRONTEND / "node_modules").is_dir() and not os.environ.get("CI"):
        pytest.skip("frontend not installed (pnpm install)")
    _photos(tmp_path / "acervo/voo 1", 3)
    done = subprocess.run(
        [shutil.which("node") or "node", str(Path(__file__).with_name("screens_browser.mjs"))],
        cwd=ROOT, text=True, capture_output=True, check=False, timeout=400,
        env=os.environ | {"ORIGIN": server.origin, "PASSWORD": PASSWORD,
                          "FOLDER": str(server.given["semidense-model"]),
                          "OUTPUT": str(server.given["output"]), "PYTHON": sys.executable,
                          "DSN": make_conninfo(server.postgres.dsn, dbname=server.postgres.name)},
    )  # fmt: skip
    assert done.stdout == "telas conferidas\n", done.stderr[-3000:]
    # the folder changed on the screen is the one of the next start
    config, _secrets = installing.installed(server.folder)
    assert config.paths["terrain"] == str(server.given["semidense-model"])


def test_accounts_are_only_the_administrators_and_a_password_is_shown_once(server):
    admin, ana = Person(server), Person(server)
    assert admin.api("GET", "/auth/session")[0] == 401
    assert admin.sign_in("admin", PASSWORD) == 202
    key = uuid.uuid4().hex
    person = {"username": "ana.lima", "displayName": " Ana Lima "}
    status, body = admin.api("POST", "/admin/accounts", person, **{"Idempotency-Key": key})
    assert status == 201 and body["data"]["account"]["displayName"] == "Ana Lima"
    temporary, ana_id = body["data"]["password"], body["data"]["account"]["userId"]
    # asked again with the same key it does not make another, nor show the password again
    assert admin.api("POST", "/admin/accounts", person, **{"Idempotency-Key": key})[0] == 409
    assert admin.api("POST", "/admin/accounts", person)[0] == 409
    for wrong in ("Ana", "an", "ana lima", "ána", "-ana"):
        assert admin.api("POST", "/admin/accounts", person | {"username": wrong})[0] == 422

    assert ana.sign_in("ana.lima", temporary) == 202
    me = ana.api("GET", "/auth/session")[1]["data"]
    assert me["temporaryPassword"] is True and me["administrator"] is False
    assert me["csrfToken"] == ana.csrf  # the same for every page of the session
    paths = {name: str(server.given[name.replace("_", "-")]) for name in
             ("output", "analysis", "mosaic", "terrain", "sparse_model",
              "semidense_model")}  # fmt: skip
    for method, path, sent in (
        ("GET", "/admin/accounts", None),
        ("POST", "/admin/accounts", {"username": "outra", "displayName": "x"}),
        ("POST", f"/admin/accounts/{ana_id}/password", None),
        ("GET", "/admin/server", None),
        ("PUT", "/admin/server", paths),
        ("GET", "/admin/scenes", None),
        ("DELETE", "/admin/scenes/CENA", None),
    ):
        assert ana.api(method, path, sent)[0] == 403, path
        assert Person(server).api(method, path, sent)[0] == 401, path
    assert admin.api("GET", "/admin/scenes")[1] == {"data": {"sizeBytes": 0, "scenes": []}}
    assert admin.api("DELETE", "/admin/scenes/CENA")[0] == 404
    # a page of another site changes nothing, even with the cookie
    for forged in ({"X-CSRF-Token": "x" * 43}, {"Origin": "https://outro"},
                   {"Sec-Fetch-Site": "cross-site"}):  # fmt: skip
        assert admin.api("POST", f"/admin/accounts/{ana_id}/password", **forged)[0] == 403
        assert admin.api("PUT", "/admin/server", paths, **forged)[0] == 403
        assert admin.api("DELETE", "/admin/scenes/CENA", **forged)[0] == 403
        assert ana.change(temporary, OTHER, **forged)[0] == 403

    listed = admin.api("GET", "/admin/accounts")[1]["items"]
    assert [a["username"] for a in listed] == ["admin", "ana.lima"]
    admin_id = listed[0]["userId"]
    assert admin.api("POST", f"/admin/accounts/{admin_id}/password")[0] == 403
    assert admin.api("POST", f"/admin/accounts/{uuid.uuid4()}/password")[0] == 404
    status, body = admin.api("POST", f"/admin/accounts/{ana_id}/password")
    assert status == 200 and body["data"]["password"] != temporary
    assert ana.api("GET", "/auth/session")[0] == 401  # signed out everywhere
    assert ana.sign_in("ana.lima", temporary) == 401
    assert ana.sign_in("ana.lima", body["data"]["password"]) == 202


def test_a_new_password_ends_the_other_sessions_and_wrong_ones_are_limited(server):
    here, there = Person(server), Person(server)
    assert here.sign_in("admin", PASSWORD) == there.sign_in("admin", PASSWORD) == 202
    # a token of the account is not a person in front of a screen
    status, body = here.api("POST", "/auth/tokens", {"name": "x", "scopes": ["session:revoke"]})
    assert status == 201
    token = Person(server)
    bearer = {"Authorization": f"Bearer {body['data']['token']}"}
    assert token.api("GET", "/auth/session", **bearer)[0] == 403
    assert token.change(PASSWORD, OTHER, **bearer)[0] == 403

    assert here.change(PASSWORD, "curta")[0] == 422
    assert here.change(PASSWORD, PASSWORD)[1]["code"] == "password_policy_failed"
    key = {"Idempotency-Key": uuid.uuid4().hex}
    assert here.change(PASSWORD, OTHER, **key)[0] == 204
    assert here.change(PASSWORD, OTHER, **key)[0] == 204  # the answer was lost and it asks again
    assert here.api("GET", "/auth/session")[0] == 200
    assert there.api("GET", "/auth/session")[0] == 401
    assert token.api("GET", "/projects", **bearer)[0] == 401
    seen = [here.change("errada errada", "mais uma senha")[1]["code"] for _ in range(6)]
    assert seen[0] == "invalid_credentials" and seen[-1] == "rate_limited"
    assert here.change(OTHER, "mais uma senha boa")[0] == 429  # not even the right one, for now


def test_the_email_goes_only_to_its_place_and_never_comes_back_whole(server):
    admin = Person(server)
    admin.sign_in("admin", PASSWORD)
    for wrong in ("sem arroba", "a@b", "a b@c.d", "x" * 260 + "@a.br"):
        assert admin.api("PUT", "/auth/account", {"inpeEmail": wrong})[0] == 422
    status, body = admin.api("PUT", "/auth/account", {"inpeEmail": " pessoa@exemplo.gov.br "})
    assert status == 200 and body["data"]["inpeEmail"] == "p•••@•••.br"
    config, secrets = installing.installed(server.folder)
    with psycopg.connect(database.dsn(config.database, secrets["database_password"])) as c:
        kept = c.execute("SELECT inpe_email FROM identity.profiles").fetchall()
        noted = c.execute("SELECT o::text FROM identity.observations o").fetchall()
    assert kept == [("pessoa@exemplo.gov.br",)] and "pessoa" not in str(noted)
    status, body = admin.api("PUT", "/auth/account", {"inpeEmail": None})
    assert status == 200 and body["data"]["inpeEmail"] is None


def test_the_folders_change_whole_or_not_at_all(server):
    admin = Person(server)
    admin.sign_in("admin", PASSWORD)
    status, body = admin.api("GET", "/admin/server")
    found = {f["name"]: f for f in body["data"]["folders"]}
    assert status == 200 and all(f["found"] for f in found.values())
    assert found["output"]["freeBytes"] > 0 and found["terrain"]["freeBytes"] is None
    assert body["data"]["address"] == server.origin and body["data"]["language"] == "pt-BR"
    paths = {name: f["path"] for name, f in found.items()}
    before = (server.folder / files.CONFIG).read_bytes()
    for name, value, reason in (("mosaic", "/nada.tif", "path_missing"),
                                ("output", "saida", "path_absolute")):  # fmt: skip
        status, body = admin.api("PUT", "/admin/server", paths | {name: value})
        assert (status, body["code"], body["detail"]) == (
            422,
            "folder_unavailable",
            f"{name}:{reason}",
        )
    assert (server.folder / files.CONFIG).read_bytes() == before
    new = str(server.folder.parent / "outra saida")
    status, body = admin.api("PUT", "/admin/server", paths | {"output": f'"{new}"'})
    assert status == 200 and body["data"]["folders"][0]["path"] == new
    assert installing.installed(server.folder)[0].paths["output"] == new


def test_the_recovery_code_gives_the_administrator_a_new_password_once(server):
    admin = Person(server)
    admin.sign_in("admin", PASSWORD)
    code = (server.folder / files.RECOVERY).read_text().split()[1]
    server.password = OTHER
    refused = _command(server, "server-recover", typed="outro código\n")
    assert refused.returncode == 1 and "não é o código de recuperação atual" in refused.stderr
    done = _command(server, "server-recover", typed=f"{code}\n")
    assert done.returncode == 0 and "Senha nova salva para admin" in done.stderr, done.stderr
    assert code not in done.stderr + done.stdout and OTHER not in done.stderr + done.stdout
    assert admin.api("GET", "/auth/session")[0] == 401
    assert admin.sign_in("admin", PASSWORD) == 401 and admin.sign_in("admin", OTHER) == 202
    assert (server.folder / files.RECOVERY).read_text().split()[1] != code
    assert _command(server, "server-recover", typed=f"{code}\n").returncode == 1


def test_the_page_comes_in_the_language_chosen_and_is_kept_by_the_browser(server):
    person = Person(server)
    status, page, headers = person.ask("GET", "/administracao")
    assert status == 200 and b'<html lang="pt-BR" data-crest>' in page
    assert person.ask("GET", "/brasao.png")[1] == CREST
    assert headers["content-security-policy"].startswith("default-src 'self'")
    assert person.ask("GET", "/", **{"If-None-Match": headers["etag"]})[0] == 304
    assert person.ask("GET", "/assets/app.js")[2]["content-type"].startswith("text/javascript")
    for missing in ("/nada.js", "/../pyproject.toml", "/assets/%2e%2e/index.map"):
        assert person.ask("GET", missing)[0] == 404


def test_a_lot_goes_from_the_folder_to_the_queue_and_says_why_it_stopped(server, tmp_path):
    admin, ana = Person(server), Person(server)
    admin.sign_in("admin", PASSWORD)
    status, body = admin.api("POST", "/projects", {"name": "Campo Grande"})
    assert status == 201
    project = f"/projects/{body['data']['projectId']}"
    photos = tmp_path / "acervo/voo 1"
    photos.mkdir(parents=True)
    # the disk of the output folder is where people look, without anyone preparing it
    roots = admin.api("GET", "/workspace/roots")[1]["items"]
    assert [r["name"] for r in roots] == [str(tmp_path)]
    found = admin.api("GET", f"/workspace/entries?rootId={roots[0]['rootId']}&kind=directory")
    assert "acervo" in [e["name"] for e in found[1]["items"]]
    assert {e["kind"] for e in found[1]["items"]} == {"directory"}

    def check(**asked):
        status, body = admin.api("POST", f"{project}/lot-checks", asked)
        assert status == 200, body
        return body["data"]

    assert check(folderPath=str(photos))["folderProblem"] == "few_photos"
    assert check(folderPath="/etc")["folderProblem"] == "folder_not_found"
    assert check(folderPath=str(tmp_path / "nada"))["folderProblem"] == "folder_not_found"
    _photos(photos, 2)
    seen = check(folderPath=str(photos), gsdMeters=2.54, region="Piracanjuba, GO")
    assert seen["folder"]["photos"] == 2 and seen["folderProblem"] is None and seen["ahead"] == 0
    assert seen["space"]["staysBytes"] > 0 and seen["region"]["sheets"] == ["2336"]
    order = {"name": "Lote 1", "folderEntryId": seen["folder"]["entryId"], "gsdMeters": 2.54,
             "decade": 1960, "photoType": "ast10", "region": "piracanjuba"}  # fmt: skip
    status, body = admin.api("POST", f"{project}/lots", order)
    assert (status, body["detail"]) == (422, "inpe_email_missing")
    admin.api("PUT", "/auth/account", {"inpeEmail": "pessoa@exemplo.gov.br"})
    assert admin.api("POST", f"{project}/lots", order | {"decade": 1965})[1]["detail"] == "decade"
    unknown = admin.api("POST", f"{project}/lots", order | {"region": "Atlântida"})
    assert (unknown[0], unknown[1]["detail"]) == (422, "region_unknown")
    status, body = admin.api("POST", f"{project}/lots", order)
    assert status == 201 and body["data"]["photos"] == 2
    assert body["data"]["region"] == "Piracanjuba, GO"
    lot = f"/lots/{body['data']['lotId']}"
    assert admin.api("GET", f"{project}/lots")[1]["items"][0]["name"] == "Lote 1"

    # there is no Windows .venv here: the real script starts, stops and says it
    ended = admin.wait(lot, lambda x: x["state"] not in ("queued", "running"))
    assert ended["state"] == "failed" and ended["failureCode"] == "stopped", ended
    assert ended["failureText"] and ended["position"] is None
    outputs = list(Path(server.given["output"]).glob("Campo_Grande-*/Lote_1/pedido.json"))
    assert len(outputs) == 1 and "pessoa@" not in outputs[0].read_text("utf-8")
    assert json.loads(outputs[0].read_text("utf-8"))["Regiao"] == ["2336"]

    # its map, from what the scripts leave in the folder; the window of folders is only of Windows
    empty = {"photos": [], "withoutPlace": [], "image": None, "imageComing": False, "area": None}
    assert admin.api("GET", f"{lot}/map")[1]["data"] == empty
    assert admin.api("GET", f"{lot}/map-image?source=landsat")[0] == 404
    assert admin.api("GET", f"{lot}/map-image?source=../segredos")[0] == 422
    made = outputs[0].with_name("mapa")
    made.mkdir()
    (made / "landsat.jpg").write_bytes(b"uma imagem")
    status, picture, headers = admin.ask("GET", f"/api/v1{lot}/map-image?source=landsat&version=1")
    assert (status, picture, headers["content-type"]) == (200, b"uma imagem", "image/jpeg")
    window = admin.api("POST", f"{project}/folder-dialog")
    assert (window[0], window[1]["detail"]) == (422, "dialog_unavailable")

    # who is not of the project sees neither the lot nor its name
    new = {"username": "ana.lima", "displayName": "Ana"}
    ana.sign_in("ana.lima", admin.api("POST", "/admin/accounts", new)[1]["data"]["password"])
    for method, path in (("GET", lot), ("GET", f"{project}/lots"), ("POST", f"{lot}/cancel"),
                         ("POST", f"{lot}/resume"), ("POST", f"{project}/lot-checks"),
                         ("GET", f"{lot}/map"), ("GET", f"{lot}/map-image?source=landsat"),
                         ("POST", f"{project}/folder-dialog"), ("GET", f"{lot}/search"),
                         ("GET", f"{lot}/files"), ("DELETE", f"{lot}?files=true"),
                         ("DELETE", f"{project}?files=true")):  # fmt: skip
        asked = {} if path.endswith("checks") else None
        assert ana.api(method, path, asked)[0] == 403, path
        assert Person(server).api(method, path, asked)[0] == 401, path
    assert ana.api("GET", "/lot-queue")[1]["items"] == []
    assert admin.api("POST", f"{lot}/cancel")[0] == 409  # it already ended
    forged = {"Origin": "https://outro"}
    assert admin.api("POST", f"{lot}/resume", **forged)[0] == 403
    assert admin.api("DELETE", lot, **forged)[0] == 403

    # an editor deletes a lot, and only the owner the project; the photographs stay
    assert admin.api("GET", f"{lot}/search")[1]["data"] is None  # it did not get there
    assert admin.api("GET", f"{lot}/files")[1]["data"]["path"] == str(outputs[0].parent)
    person = admin.api("GET", "/people")[1]["items"]
    person = next(p["userId"] for p in person if p["displayName"] == "Ana")
    shared = {"visibility": "private", "members": [{"userId": person, "role": "editor"}]}
    assert admin.api("PUT", f"{project}/access", shared)[0] == 200
    assert ana.api("DELETE", f"{lot}?files=true")[1] == {"data": {"filesLeft": False}}
    assert not outputs[0].exists() and ana.api("GET", lot)[0] == 404
    assert ana.api("DELETE", project)[0] == 403
    assert admin.api("DELETE", project)[1] == {"data": {"filesLeft": False}}
    assert admin.api("GET", project)[0] == 404 and admin.api("GET", "/projects")[1]["items"] == []
    assert len(list((tmp_path / "acervo").rglob("*.tif"))) >= 2


def test_an_open_page_does_not_hold_the_server_on(server):
    trusted = ssl.create_default_context(cafile=server.folder / files.CERTIFICATE)
    with socket.create_connection(("localhost", server.port)) as raw:
        page = trusted.wrap_socket(raw, server_hostname="localhost")
        page.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
        assert page.recv(10) == b"HTTP/1.1 3"  # sent to the right address, and still connected
        began = time.monotonic()
        server.process.send_signal(signal.SIGINT)
        assert server.process.wait(20) == 0
        assert time.monotonic() - began < 10
        page.close()
    assert "Traceback" not in server.process.stderr.read().decode()
