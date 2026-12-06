"""`python -m dsgeorref`: the CLI of EPIC-020 (BC-016), a thin adapter over the shared core.

The commands, their arguments and options come from the published contract `cli.json`,
so the parser cannot drift from it. Exit codes follow the contract: 0 success, then one
code per REST Problem code (see `session.EXIT_CODES`), the final state of `jobs wait`,
13 on --timeout and 130 when interrupted.
"""

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import IO, Any, NoReturn
from uuid import UUID

from . import language, ops
from .commands import ARGUMENTS, CHOICES, HANDLERS, TEXT
from .language import LanguageError, Messages
from .session import Session, public
from .watch import Clock, follow, wait
from .writes import WRITES

CONTRACT = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/operator_experience/cli"
    / "cli-estavel-para-projetos-ingestao-jobs-e-resultados/cli.json"
)
SUPPORTED = "1.20.0"
STREAMS = ("jobs wait",)
INTERRUPTED = 130
# How each option of the contract is parsed; `range` is inclusive, None means unbounded.
OPTIONS: dict[str, dict[str, Any]] = {
    "--limit": {"range": (1, 200), "default": 100, "help": "arg.limit"},
    "--cursor": {"help": "arg.cursor"},
    "--parent": {"help": "arg.parent"},
    "--after": {"range": (0, None), "default": 0, "help": "arg.after"},
    "--name": {"help": "arg.name"},
    "--description": {"help": "arg.description"},
    "--revision": {"range": (1, None), "required": True, "help": "arg.revision"},
    "--sha256": {"help": "arg.sha256"},
    "--plan": {"type": UUID, "required": True, "help": "arg.plan"},
    "--mode": {"choices": ("worker", "direct"), "default": "worker", "help": "arg.mode"},
    "--idempotency-key": {"help": "arg.idempotency_key"},
    "--follow": {"flag": True, "help": "arg.follow"},
    "--timeout": {"range": (1, None), "help": "arg.timeout"},
    "--share": {"type": float, "help": "arg.share"},
    "--max-stages": {"range": (1, 1024), "help": "arg.max_stages"},
}
OVERRIDES: dict[tuple[str, str], dict[str, Any]] = {
    ("jobs items", "--cursor"): {"range": (0, None), "default": 0},
    ("jobs attempts", "--cursor"): {"range": (0, None), "default": 0},
    ("jobs events", "--limit"): {"range": (1, 500)},
    ("projects create", "--name"): {"required": True},
}


# What a personal access token looks like: never echoed back, even in a usage error.
SECRET = re.compile(r"pat_[A-Za-z0-9_-]+")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class Parser(argparse.ArgumentParser):
    """argparse that never repeats a token typed on the command line by mistake."""

    def error(self, message: str) -> NoReturn:
        super().error(SECRET.sub("pat_***", message))


def shown(value: Any) -> str:
    """Text output: values from the server never reach the terminal as control codes."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return CONTROL.sub(lambda match: f"\\x{ord(match.group()):02x}", text)


def load_contract(path: Path = CONTRACT) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    known = set(HANDLERS) | set(WRITES) | set(STREAMS)
    if document.get("version") != SUPPORTED or set(document["commands"]) != known:
        raise ValueError("unsupported CLI contract")
    return document


def bounded(low: int, high: int | None) -> Callable[[str], int]:
    def parse(text: str) -> int:
        value = int(text)
        if value < low or (high is not None and value > high):
            raise ValueError(text)
        return value

    parse.__name__ = "int"
    return parse


def common(m: Messages) -> Parser:
    parent = Parser(add_help=False)
    parent.add_argument("-h", "--help", action="help", help=m("help.help"))
    parent.add_argument(
        "--json", action="store_true", default=argparse.SUPPRESS, help=m("help.json")
    )
    parent.add_argument(
        "--lang", choices=language.SUPPORTED, default=argparse.SUPPRESS, help=m("help.lang")
    )
    return parent


def _option(
    leaf: argparse.ArgumentParser, option: str, settings: dict[str, Any], m: Messages
) -> None:
    if settings.get("flag"):
        leaf.add_argument(option, action="store_true", help=m(settings["help"]))
        return
    low_high = settings.get("range")
    leaf.add_argument(
        option,
        type=bounded(*low_high) if low_high else settings.get("type", str),
        default=settings.get("default"),
        required=settings.get("required", False),
        choices=settings.get("choices"),
        help=m(settings["help"]),
    )


def _leaf(group: Any, name: str, spec: dict[str, Any], m: Messages, shared: Any) -> None:
    action = name.split(" ", 1)[1]
    leaf = group.add_parser(
        action, help=m(f"cmd.{name.replace(' ', '.')}"), add_help=False, parents=[shared]
    )
    leaf.set_defaults(command=name)
    for argument in spec.get("arguments", []):
        key, kind = ARGUMENTS[argument]
        leaf.add_argument(argument, type=kind, help=m(key), choices=CHOICES.get(argument))
    for option in spec.get("options", []):
        _option(leaf, option, OPTIONS[option] | OVERRIDES.get((name, option), {}), m)


def build_parser(contract: dict[str, Any], m: Messages) -> argparse.ArgumentParser:
    shared = common(m)
    parser = Parser(
        prog="dsgeorref",
        description=m("help.description"),
        epilog=m("help.epilog"),
        add_help=False,
        parents=[shared],
    )
    groups = parser.add_subparsers(
        dest="group", required=True, title=m("help.commands"), parser_class=Parser
    )
    names = sorted({name.split(" ")[0] for name in contract["commands"]})
    subgroups = {}
    for name in [*names, "language", "ops"]:
        sub = groups.add_parser(name, help=m(f"cmd.{name}"), add_help=False, parents=[shared])
        subgroups[name] = sub.add_subparsers(
            dest="action", required=name != "language", parser_class=Parser
        )
    for name, spec in contract["commands"].items():
        _leaf(subgroups[name.split(" ")[0]], name, spec, m, shared)
    setter = subgroups["language"].add_parser(
        "set", help=m("cmd.language.set"), add_help=False, parents=[shared]
    )
    setter.add_argument("value", choices=language.SUPPORTED, help=m("arg.language"))
    for action in ops.COMMANDS:
        leaf = subgroups["ops"].add_parser(
            action, help=m(f"cmd.ops.{action}"), add_help=False, parents=[shared]
        )
        if action == "replay":  # EPIC-104
            leaf.add_argument("bundle", help=m("arg.replay_bundle"))
            leaf.add_argument("--profile", help=m("arg.replay_profile"))
            leaf.add_argument("--public-key", help=m("arg.replay_public_key"))
        corpus_arguments(leaf, action, m)
    return parser


def corpus_arguments(leaf: argparse.ArgumentParser, action: str, m: Messages) -> None:
    """Arguments of the corpus and georeferencing commands (EPIC-021 to EPIC-024)."""
    if action.startswith(("corpus-", "georef-")):  # EPIC-021, EPIC-023
        leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
    if action in (
        "corpus-verify",
        "georef-run",
        "georef-evaluate",
        "georef-search",
        "georef-search-evaluate",
        "georef-verify",
    ):
        leaf.add_argument("--root", help=m("arg.corpus_root"))
    if action == "georef-search-evaluate":  # EPIC-022 Lote 4
        leaf.add_argument("--search", required=True, help=m("arg.search_folder"))
    if action == "georef-search":  # EPIC-022 Lote 3
        leaf.add_argument("--profile", required=True, help=m("arg.search_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.search_out"))
        leaf.add_argument("--sheet", required=True, help=m("arg.search_sheet"))
        leaf.add_argument("--pair", action="append", help=m("arg.georef_pair"))
    if action in ("georef-evaluate", "georef-verify"):  # EPIC-023 Lote 5, EPIC-024 Lote 4
        leaf.add_argument("--candidates", required=True, help=m("arg.georef_candidates"))
    if action == "georef-evaluate":  # EPIC-024 Lote 4
        leaf.add_argument("--verdicts", help=m("arg.sgv_verdicts"))
        leaf.add_argument("--result", help=m("arg.sgv_result"))
        leaf.add_argument("--split", help=m("arg.sgv_split"))
    if action == "georef-verify":  # EPIC-024 Lote 4
        leaf.add_argument("--sgv-profile", required=True, help=m("arg.sgv_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.sgv_out"))
    if action == "georef-run":  # EPIC-023 Lote 4
        leaf.add_argument("--profile", required=True, help=m("arg.georef_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.georef_out"))
        leaf.add_argument("--pair", action="append", help=m("arg.georef_pair"))
        leaf.add_argument("--search", help=m("arg.georef_search"))
    if action.startswith("quality-profile-"):  # EPIC-025 Lote 2
        profile_arguments(leaf, action, m)
    if action == "corpus-gate":  # EPIC-021 Lote 4
        leaf.add_argument("--result", required=True, help=m("arg.corpus_result"))
        leaf.add_argument("--profile", required=True, help=m("arg.corpus_profile"))


def render(command: str, document: dict[str, Any], out: IO[str], err: IO[str], m: Messages) -> None:
    if "data" in document:
        for key, value in document["data"].items():
            print(f"{key}: {shown(value)}", file=out)
        return
    columns, items = TEXT[command], document["items"]
    if not items:
        print(m("info.empty"), file=err)
        return
    print("\t".join(columns), file=out)
    for item in items:
        cells = ("" if item.get(c) is None else shown(item.get(c)) for c in columns)
        print("\t".join(cells), file=out)
    following = document["page"].get("nextCursor")
    if following is not None:
        print(m("info.more", cursor=following), file=err)


def _language(
    env: Mapping[str, str], args: Any, out: IO[str], err: IO[str], m: Messages, source: str
) -> int:
    if getattr(args, "action", None) == "set":
        try:
            language.keep(env, args.value)
        except OSError:  # a link or a file the user cannot write: never written through
            print(m("error.preference", path=language.preference_path(env)), file=err)
            return 1
        print(Messages(args.value)("info.language_set", language=args.value), file=out)
    else:
        print(m("info.language", language=m.language, source=m(f"source.{source}")), file=out)
    return 0


def _unknown_language(error: LanguageError, err: IO[str]) -> int:
    for code in language.SUPPORTED:  # neither language is known yet: say it in both
        said = Messages(code)
        where = said(f"source.{error.source}")
        print(said("error.language", value=error.value, source=where), file=err)
    return 2


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
    session: Callable[[Mapping[str, str]], Session] = Session,
    clock: Clock | None = None,
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    env, out, err = os.environ if env is None else env, out or sys.stdout, err or sys.stderr
    try:
        chosen, source = language.resolve(argv, env)
    except LanguageError as error:
        return _unknown_language(error, err)
    m = Messages(chosen)
    language.localize_argparse(m)
    try:
        with redirect_stdout(out), redirect_stderr(err):  # argparse writes to sys.std*
            args = build_parser(load_contract(), m).parse_args(argv)
    except SystemExit as exit_:
        return int(exit_.code or 0)
    except (OSError, ValueError, KeyError):
        print(m("error.configuration"), file=err)
        return 1
    if args.group == "language":
        return _language(env, args, out, err, m, source)
    try:
        if args.group == "ops":
            return ops.run(args.action, env, err, m, args, out)
        return run(args, session(env), out, err, m, clock or Clock())
    except KeyboardInterrupt:
        print(m("info.interrupted"), file=err)
        return INTERRUPTED


def run(args: Any, session: Session, out: IO[str], err: IO[str], m: Messages, clock: Clock) -> int:
    as_json = getattr(args, "json", False)
    try:
        if args.command == "jobs wait":
            return wait(session, args, out, err, as_json, m, clock)
        if args.command == "jobs events" and args.follow:
            return follow(session, args, out, as_json, clock)
        document = (HANDLERS | WRITES)[args.command](session, args)
    except KeyboardInterrupt:
        raise
    except Exception as raised:
        error = public(raised, session)
        message = m(error.message)
        if as_json:
            problem = {"code": error.code, "message": message}
            print(json.dumps(problem, ensure_ascii=False), file=err)
        else:
            print(f"dsgeorref: {message} ({error.code})", file=err)
        return error.exit_code
    if as_json:
        print(json.dumps(document, ensure_ascii=False), file=out)
    else:
        render(args.command, document, out, err, m)
    return 0


def profile_arguments(leaf: argparse.ArgumentParser, action: str, m: Messages) -> None:
    """Arguments of the QualityProfile registry commands (EPIC-025)."""
    leaf.add_argument("registry", help=m("arg.qp_registry"))
    if action == "quality-profile-init":
        leaf.add_argument(
            "--kind", required=True, choices=("official", "custom"), help=m("arg.qp_kind")
        )
    if action in ("quality-profile-init", "quality-profile-clone"):
        leaf.add_argument("--id", required=True, help=m("arg.qp_id"))
    if action == "quality-profile-register":
        leaf.add_argument("profile", help=m("arg.qp_profile"))
    if action in ("quality-profile-retire", "quality-profile-show"):
        leaf.add_argument("ref", help=m("arg.qp_ref"))
    if action in ("quality-profile-register", "quality-profile-retire", "quality-profile-clone"):
        leaf.add_argument("--by", required=True, help=m("arg.qp_by"))
        leaf.add_argument("--reason", required=True, help=m("arg.qp_reason"))
    if action != "quality-profile-init":
        required = action == "quality-profile-clone"
        leaf.add_argument("--official", required=required, help=m("arg.qp_official"))
    if action == "quality-profile-clone":  # EPIC-025 Lote 3
        leaf.add_argument("--from", dest="source", required=True, help=m("arg.qp_from"))
        leaf.add_argument("--version", help=m("arg.qp_version"))
        leaf.add_argument("--set", action="append", help=m("arg.qp_set"))
        leaf.add_argument("--min-inliers", type=int, help=m("arg.qp_min_inliers"))
