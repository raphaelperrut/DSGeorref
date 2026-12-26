"""EPIC-020 Lote 1: the CLI contract, its parser and its two languages (no database).

The parser is built from `cli.json`; every command names a REST operation with the same
permission; every message exists in English and Portuguese; the language follows the
precedence the Owner decided (--lang, the user's preference, the installation).
"""

import argparse
import inspect
import json
import os
import stat

import pytest
from conftest import ROOT
from dsgeorref.contexts.operator_experience.adapters.cli import language, main, ops
from dsgeorref.contexts.operator_experience.adapters.cli.commands import HANDLERS, TEXT
from dsgeorref.contexts.operator_experience.adapters.cli.session import EXIT_CODES
from dsgeorref.contexts.operator_experience.adapters.cli.watch import FINAL, TIMEOUT
from dsgeorref.contexts.operator_experience.adapters.cli.writes import WRITES

CONTRACT = main.load_contract()
CATALOG = {
    op["operation_id"]: op
    for op in json.loads(
        (ROOT / "contracts/http/OPERATION_CATALOG.json").read_text(encoding="utf-8")
    )["operations"]
}


def test_epic_020_contrato_every_command_is_a_rest_operation_with_its_permission():
    assert CONTRACT["version"] == "1.103.0" and CONTRACT["owner"] == "BC-016"
    assert set(CONTRACT["commands"]) == set(HANDLERS) | set(WRITES) | set(main.STREAMS)
    for name, command in CONTRACT["commands"].items():
        operation = CATALOG[command["operation"]]
        assert operation["permission"] == command["permission"], name
        # A command changes state exactly when its operation does, and then needs a key.
        assert command.get("mutation", False) is operation["mutating"], name
        assert operation["method"] == ("GET" if not operation["mutating"] else operation["method"])
        if operation["mutating"]:
            assert "--idempotency-key" in command["options"], name
            assert operation["idempotency"] == "Obrigatória", name
    lists = {n for n, c in CONTRACT["commands"].items() if "list" in c["operation"] or n in TEXT}
    assert set(TEXT) <= lists


def test_epic_020_contrato_exit_codes_follow_the_problem_codes():
    contract = {int(code) for code in CONTRACT["exit_codes"]}
    assert contract == {0, *EXIT_CODES.values(), *FINAL.values(), TIMEOUT, main.INTERRUPTED}
    errors = set(CATALOG["get_jobs_jobid"]["error_codes"])
    assert errors == set(EXIT_CODES)  # every Problem code has its exit code


def leaves(parser, prefix=()):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                yield from leaves(sub, (*prefix, name))
            return
    yield " ".join(prefix)


def test_epic_020_contrato_the_parser_is_the_contract():
    parser = main.build_parser(CONTRACT, language.Messages("en"))
    commands = set(leaves(parser))
    assert commands == set(CONTRACT["commands"]) | {"language set"} | {
        f"ops {action}" for action in ops.COMMANDS
    }


def test_epic_020_idioma_every_message_exists_in_both_languages():
    messages = language.CATALOG["messages"]
    assert language.SUPPORTED == ("en", "pt-BR")
    for key, texts in messages.items():
        assert set(texts) == set(language.SUPPORTED), key
        assert all(text.strip() for text in texts.values()), key
    needed = {f"cmd.{name.replace(' ', '.')}" for name in CONTRACT["commands"]}
    needed |= {f"cmd.{name.split(' ')[0]}" for name in CONTRACT["commands"]}
    needed |= {f"error.{code}" for code in EXIT_CODES}
    needed |= {f"source.{s}" for s in ("flag", "user", "instance", "default")}
    needed |= {"cmd.ops"} | {f"cmd.ops.{action}" for action in ops.COMMANDS}
    needed |= (
        {key for key, _kind in main.ARGUMENTS.values()} if hasattr(main, "ARGUMENTS") else set()
    )
    needed |= {settings["help"] for settings in main.OPTIONS.values()}
    assert needed <= set(messages)


def test_epic_020_idioma_argparse_strings_still_exist_in_argparse():
    source = inspect.getsource(argparse)
    for text in language.CATALOG["argparse"]:
        assert repr(text)[1:-1] in source or text in source, text


@pytest.mark.parametrize(
    ("argv", "words"),
    (
        (["--lang", "en", "--help"], ("usage:", "commands", "show this help and exit")),
        (["--lang", "pt-BR", "--help"], ("uso:", "comandos", "mostra esta ajuda e sai")),
        (["jobs", "items", "--help", "--lang", "en"], ("positional arguments", "items per page")),
        (["jobs", "items", "--help"], ("argumentos posicionais", "itens por página")),
    ),
)
def test_epic_020_idioma_help_in_both_languages_with_the_option_anywhere(cli, argv, words):
    result = cli(*argv)
    assert result.code == 0, result.err
    for word in words:
        assert word in result.out, word


def test_epic_020_idioma_usage_errors_are_localized(cli):
    english = cli("--lang", "en", "jobs", "items", "not-a-uuid")
    assert english.code == 2 and "invalid UUID value" in english.err
    portuguese = cli("jobs", "items", "not-a-uuid")
    assert portuguese.code == 2 and "valor UUID inválido" in portuguese.err


def test_epic_020_idioma_precedence_flag_then_user_then_installation(cli, tmp_path):
    def shown(*argv, **env):
        result = cli(*argv, **env)
        assert result.code == 0, result.err
        return result.out.strip()

    assert shown("language") == "idioma: pt-BR (origem: o padrão)"
    assert shown("language", DSGEOREF_LANGUAGE="en") == (
        "language: en (source: the installation (DSGEOREF_LANGUAGE))"
    )
    assert shown("language", "set", "pt-BR", DSGEOREF_LANGUAGE="en") == (
        "a sua preferência de idioma agora é pt-BR"
    )
    assert shown("language", DSGEOREF_LANGUAGE="en") == "idioma: pt-BR (origem: a sua preferência)"
    assert shown("--lang", "en", "language", DSGEOREF_LANGUAGE="en") == (
        "language: en (source: --lang)"
    )
    path = tmp_path / "config" / "dsgeorref" / "cli.json"
    assert json.loads(path.read_text()) == {"language": "pt-BR"}
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700


@pytest.mark.parametrize(
    ("argv", "env"),
    ((["language"], {"DSGEOREF_LANGUAGE": "fr"}), (["--lang", "es", "language"], {})),
)
def test_epic_020_idioma_an_unknown_language_is_refused_in_both(cli, argv, env):
    result = cli(*argv, **env)
    assert result.code == 2
    assert "unknown language" in result.err and "idioma desconhecido" in result.err


def test_epic_020_idioma_a_corrupt_preference_is_refused(cli, tmp_path):
    path = tmp_path / "config" / "dsgeorref" / "cli.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    assert cli("language").code == 2


def test_epic_020_dominio_help_and_language_need_no_token_nor_database(tmp_path):
    import io

    def refuse(_env):
        raise AssertionError("no session for local commands")

    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    for argv in (["--help"], ["language"], ["language", "set", "en"]):
        out, err = io.StringIO(), io.StringIO()
        assert main.main(argv, env, out, err, session=refuse) == 0, err.getvalue()


def test_epic_020_contrato_an_unsupported_contract_fails_closed(tmp_path):
    changed = dict(CONTRACT, version="2.0.0")
    path = tmp_path / "cli.json"
    path.write_text(json.dumps(changed))
    with pytest.raises(ValueError):
        main.load_contract(path)


def test_epic_020_contrato_text_columns_are_fields_of_the_items():
    import yaml

    openapi = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
    schemas = openapi["components"]["schemas"]
    for command, columns in TEXT.items():
        response = CATALOG[CONTRACT["commands"][command]["operation"]]["response_schema"]
        item = schemas[response]["properties"]["items"]["items"]["$ref"].rsplit("/", 1)[1]
        assert set(columns) <= set(schemas[item]["properties"]), command
