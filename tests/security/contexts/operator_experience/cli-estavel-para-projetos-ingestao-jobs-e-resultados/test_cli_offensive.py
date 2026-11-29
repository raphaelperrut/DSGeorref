"""EPIC-020 Lote 3: offensive tests of the CLI (BC-016), against real BC-002 decisions.

A token must never be echoed back, even when typed on the command line by mistake; the
token file is read only when it is a regular private file of the user, never through a
link; data from the server cannot drive the terminal; the preference file is never
written through a link; and a token or role that does not allow an action gets the
code of its Problem, never a partial effect.
"""

import json
import os

import pytest
from conftest import token

READS = ["project:list", "project:read", "job:read"]
# A well-formed token that was never issued (built here, so it is no literal secret).
FORGED = "pat_" + "forged" * 4


@pytest.mark.parametrize(
    "argv",
    (
        ["projects", "list", "--token", "pat_TYPEDBYMISTAKE0123456789"],
        ["projects", "list", "pat_TYPEDBYMISTAKE0123456789"],
        ["projects", "show", "pat_TYPEDBYMISTAKE0123456789"],
    ),
)
def test_a_token_typed_on_the_command_line_is_never_echoed(cli, argv):
    result = cli(*argv)
    assert result.code == 2
    assert "TYPEDBYMISTAKE" not in result.out + result.err


@pytest.fixture
def secret(api):
    return token(api, "admin", READS)


def test_the_token_file_is_read_only_when_regular_and_private(cli, secret, tmp_path):
    real = tmp_path / "token"
    real.write_text(secret)
    real.chmod(0o600)
    assert cli("projects", "list", DSGEOREF_TOKEN_FILE=str(real)).code == 0
    link = tmp_path / "link"
    link.symlink_to(real)
    assert cli("projects", "list", DSGEOREF_TOKEN_FILE=str(link)).code == 3  # never through
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo, 0o600)
    assert cli("projects", "list", DSGEOREF_TOKEN_FILE=str(fifo)).code == 3  # never blocks
    assert cli("projects", "list", DSGEOREF_TOKEN_FILE=str(tmp_path)).code == 3
    big = tmp_path / "big"
    big.write_text(secret + "\n" + "x" * 5000)
    big.chmod(0o600)
    assert cli("projects", "list", DSGEOREF_TOKEN_FILE=str(big)).code == 3
    binary = tmp_path / "binary"
    binary.write_bytes(b"\xff\xfe" + secret.encode())
    binary.chmod(0o600)
    assert cli("projects", "list", DSGEOREF_TOKEN_FILE=str(binary)).code == 3
    for mode in (0o640, 0o604, 0o660):
        real.chmod(mode)
        assert cli("projects", "list", DSGEOREF_TOKEN_FILE=str(real)).code == 3, oct(mode)


def test_server_data_cannot_drive_the_terminal(api, cli):
    owner = token(api, "admin", ["project:create", "project:read"])
    evil = "Acervo\x1b]0;pwned\x07\x1b[2J\rfim"
    created = cli("projects", "create", "--name", evil, "--json", token=owner)
    if created.code != 0:  # the catalog may refuse control characters outright: also safe
        assert created.code == 2, created.err
        return
    project = created.json()["data"]["projectId"]
    text = cli("projects", "show", project, token=owner)
    assert "\x1b" not in text.out and "\x07" not in text.out and "\r" not in text.out
    assert "\\x1b" in text.out
    as_json = cli("projects", "show", project, "--json", token=owner)
    assert "\x1b" not in as_json.out  # JSON escapes control characters
    assert json.loads(as_json.out)["data"]["name"] == evil


def test_the_preference_is_never_written_through_a_link(cli, tmp_path):
    victim = tmp_path / "victim"
    folder = tmp_path / "config" / "dsgeorref"
    folder.mkdir(parents=True)
    (folder / "cli.json").symlink_to(victim)
    victim.write_text('{"language": "pt-BR"}')  # readable as a preference
    result = cli("language", "set", "en")
    assert result.code == 1 and result.out == "" and "cli.json" in result.err
    assert victim.read_text() == '{"language": "pt-BR"}'
    victim.write_text("keep me")  # not a preference at all: refused when read
    assert cli("language", "set", "en").code == 2
    assert victim.read_text() == "keep me"


def test_a_scope_or_role_that_does_not_allow_changes_nothing(api, cli):
    reader = token(api, "admin", READS)  # an administrator, but a read-only token
    created = cli("projects", "create", "--name", "Nope", "--json", token=reader)
    assert created.code == 4 and json.loads(created.err)["code"] == "forbidden"
    listed = cli("projects", "list", "--json", token=reader).json()["items"]
    assert "Nope" not in [project["name"] for project in listed]


def test_a_forged_token_is_unauthorized_everywhere(api, cli):
    job = api.create("admin", api.project()).json()["data"]["jobId"]
    for argv in (
        ["projects", "list"],
        ["jobs", "wait", job],
        ["jobs", "show", job],
        ["admin", "governor"],
    ):
        assert cli(*argv, token=FORGED).code == 3, argv
    # Known, pre-existing (EPIC-017 rest-sse.json authorization_order, also over REST): a
    # job is read before the caller is authenticated, so an unknown job id answers
    # not_found even to a forged token. Reported to the Owner on #179.
    unknown = cli("jobs", "show", "00000000-0000-7000-8000-000000000000", token=FORGED)
    assert unknown.code == 5
