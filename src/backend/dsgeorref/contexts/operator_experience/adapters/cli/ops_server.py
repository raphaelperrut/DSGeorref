"""`dsgeorref ops server-setup|server-check|server-run|server-recover FOLDER` (EPIC-113, ADR-079).

server-setup asks, in the language chosen first, what was not given as an option and installs
the server; run again, it goes on from where it stopped with the answers it already has.
server-check says what is missing (exit 0 nothing, 3 something). server-run serves until it is
stopped. server-recover gives the administrator a new password, with the recovery code. A
password is never an option: it is typed without echo, or comes in the environment
variables below for an unattended installation. Exit 1: refused, with the reason.
"""

import argparse
import getpass
import json
import socket
from collections.abc import Callable, Mapping
from importlib import import_module
from pathlib import Path
from typing import IO, Any

from .language import SUPPORTED, Messages
from .ops_import import bring, import_arguments

CONFIG = "dsgeorref.contexts.release_installation.domain.server.config"
FILES = "dsgeorref.contexts.release_installation.adapters.server.files"
INSTALLING = "dsgeorref.contexts.release_installation.adapters.server.installing"
MODELS = "dsgeorref.contexts.release_installation.adapters.server.models"
ADMIN_PASSWORD, POSTGRES_PASSWORD = (
    "DSGEOREF_SETUP_ADMIN_PASSWORD",
    "DSGEOREF_SETUP_POSTGRES_PASSWORD",
)
PATHS = ("output", "analysis", "mosaic", "terrain", "sparse-model", "semidense-model")
PORT, POSTGRES_PORT = 8443, 5432
Ask = Callable[[str], str]


def server_arguments(leaf: argparse.ArgumentParser, action: str, m: Messages) -> None:
    leaf.add_argument("folder", help=m("arg.server_folder"))
    if action == "server-import":
        import_arguments(leaf, m)
    if action != "server-setup":
        return
    leaf.add_argument("--language", choices=SUPPORTED, help=m("arg.server_language"))
    leaf.add_argument("--host", help=m("arg.server_host"))
    leaf.add_argument("--port", type=int, help=m("arg.server_port"))
    for name in PATHS:
        leaf.add_argument(f"--{name}", help=m(f"arg.server_{name.replace('-', '_')}"))
    leaf.add_argument("--administrator", help=m("arg.server_administrator"))
    leaf.add_argument("--postgres-port", type=int, help=m("arg.server_postgres_port"))
    leaf.add_argument("--postgres-user", default="postgres", help=m("arg.server_postgres_user"))
    leaf.add_argument("--database", help=m("arg.server_database"))


class Questions:
    """An option answers its question; Enter keeps what is between brackets."""

    def __init__(self, args: Any, m: Messages, ask: Ask, hidden: Ask) -> None:
        self.args, self.m, self._ask, self._hidden = args, m, ask, hidden

    def text(self, name: str, before: Any = None) -> str:
        given = getattr(self.args, name)
        if given is not None:
            return str(given)
        shown = f" [{before}]" if before is not None else ""
        while True:
            typed = self._ask(f"{self.m(f'ask.server_{name}')}{shown}: ").strip().strip('"')
            if typed or before is not None:
                return typed or str(before)

    def path(self, name: str, before: str | None) -> str:
        """Asked again at once when it is not there: nobody types everything twice."""
        while True:
            text = self.text(name, before)
            problem = import_module(INSTALLING).path_problem(name, Path(text))
            if problem is None or getattr(self.args, name) is not None:
                return text
            print(self.m(f"server.error_{problem}", path=text))

    def model(self, name: str, before: str | None) -> str:
        """One of the AI models: blank means that the system brings it."""
        models = import_module(MODELS)
        own = str(models.place(Path(self.args.folder), name))
        if getattr(self.args, name) == "":
            return own
        if getattr(self.args, name) is None and before is None:
            typed = self._ask(f"{self.m(f'ask.server_{name}')}: ").strip().strip('"')
            if not typed:
                return own
            problem = import_module(INSTALLING).path_problem(name, Path(typed))
            if problem is None:
                return typed
            print(self.m(f"server.error_{problem}", path=typed))
            return self.model(name, before)
        return own if before == own else self.path(name, before)

    def number(self, name: str, before: int) -> int:
        text = self.text(name, before)
        return int(text) if text.isdecimal() else -1  # refused with the reason, as a port

    def password(self, env: Mapping[str, str], variable: str, key: str, twice: bool) -> str:
        if env.get(variable):
            return env[variable]
        while True:
            typed = self._hidden(self.m(key) + ": ")
            if not twice:
                return typed
            if len(typed) < import_module(INSTALLING).MIN_PASSWORD:
                minimum = import_module(INSTALLING).MIN_PASSWORD
                print(self.m("server.error_admin_password", minimum=minimum))
                continue
            if typed == self._hidden(self.m("ask.server_again") + ": "):
                return typed
            print(self.m("server.passwords_differ"))


def _language(args: Any, before: Any, ask: Ask) -> str:
    """Asked in both languages, before any other question."""
    if args.language:
        return str(args.language)
    known = before.language if before else None
    default = "2" if known == "en" else "1"
    while True:
        typed = ask(f"Idioma / Language: 1 Português (Brasil), 2 English (US) [{default}]: ")
        found = {"1": "pt-BR", "2": "en"}.get(typed.strip() or default)
        if found:
            return found


def _database(q: Questions, old: dict[str, Any], made: bool) -> dict[str, Any]:
    """The database already made stays; before that, another name or port can be given."""
    if made or (old and q.args.database is None and q.args.postgres_port is None):
        return old
    name = q.args.database or old.get("name") or "dsgeorref"
    port = q.number("postgres_port", old.get("port") or POSTGRES_PORT)
    return {"host": "127.0.0.1", "port": port, "name": name, "user": name}


def _config(q: Questions, language: str, before: Any, made: bool) -> Any:
    old = before.document() if before else {"address": {}, "paths": {}, "database": {}}
    host = q.text("host", old["address"].get("host") or socket.gethostname().lower())
    port = q.number("port", old["address"].get("port") or PORT)
    paths = {}
    for option in PATHS:
        name = option.replace("-", "_")
        asked = q.model if name.endswith("_model") else q.path
        paths[name] = asked(name, old["paths"].get(name))
    document = {
        "schema_version": import_module(CONFIG).VERSION,
        "language": language,
        "address": {"host": host.lower(), "port": port},
        "paths": paths,
        "database": _database(q, old["database"], made),
    }
    return import_module(CONFIG).parse(document)


def _setup(args: Any, env: Mapping[str, str], err: IO[str], ask: Ask, hidden: Ask) -> Any:
    folder, module = Path(args.folder), import_module(INSTALLING)
    before = import_module(FILES).read_config(folder)
    language = args.language = _language(args, before, ask)  # a refusal speaks it too
    m = Messages(language)
    q = Questions(args, m, ask, hidden)
    made = before is not None and not module.needs_postgres(folder, before)
    config = _config(q, language, before, made)
    module.check_paths(folder, config)  # before asking for any password
    account = ("", "")  # nobody is asked when the administrator already exists
    if module.needs_administrator(folder, config):
        user = q.text("administrator", "admin")
        account = (user, q.password(env, ADMIN_PASSWORD, "ask.server_password", True))
        module.check_people(*account)
    postgres = ""
    if module.needs_postgres(folder, config):
        postgres = q.password(env, POSTGRES_PASSWORD, "ask.server_postgres_password", False)
    people = module.People(*account, args.postgres_user, postgres)
    report = module.install(
        folder, config, people, lambda step: print("  " + m(f"server.step_{step}"), file=err)
    )
    print(m("server.done", address=report["address"]), file=err)
    if report["recovery"]:
        print(m("server.recovery", path=report["recovery"]), file=err)
    return report


def _recover(
    folder: Path, args: Any, env: Mapping[str, str], err: IO[str], ask: Ask, hidden: Ask
) -> None:
    config, _secrets = import_module(INSTALLING).installed(folder)
    args.language = config.language  # what is said, and a refusal, in the server's language
    m = Messages(config.language)
    code = ask(m("ask.server_recovery") + ": ")
    password = Questions(args, m, ask, hidden).password(
        env, ADMIN_PASSWORD, "ask.server_password", True
    )
    user = import_module(INSTALLING).recover(folder, code, password)
    path = folder / import_module(FILES).RECOVERY
    print(m("server.recovered", user=user), file=err)
    print(m("server.recovery", path=path), file=err)


def server(
    action: str,
    args: Any,
    env: Mapping[str, str],
    err: IO[str],
    m: Messages,
    out: IO[str] | None,
    ask: Ask = input,
    hidden: Ask = getpass.getpass,
) -> int:
    error: Any = import_module(CONFIG).SetupError
    folder = Path(args.folder)
    try:
        if action == "server-setup":
            report, code = _setup(args, env, err, ask, hidden), 0
            if not getattr(args, "json", False):  # a person was told already
                return 0
        elif action == "server-check":
            report, code = import_module(INSTALLING).check(folder)
        elif action == "server-recover":
            _recover(folder, args, env, err, ask, hidden)
            return 0
        elif action == "server-import":
            bring(folder, args, err)
            return 0
        else:
            module = import_module(INSTALLING)
            config, _secrets = module.installed(folder)
            speak = m if getattr(args, "lang", None) else Messages(config.language)
            module.run(folder, lambda at: print(speak("server.on", address=at), file=err))
            return 0
    except error as refused:
        chosen = Messages(args.language) if getattr(args, "language", None) else m
        print(chosen(f"server.error_{refused.code}", **refused.values), file=err)
        return 1
    except EOFError:
        print(m("server.error_unattended"), file=err)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
    return code
