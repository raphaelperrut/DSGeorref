"""Bilingual help and messages of the CLI (EPIC-020, Owner decision 9 of #179).

The installation chooses the instance language (DSGEOREF_LANGUAGE); each user may keep
another one (`language set`), and `--lang` overrides both for one call. An unknown value
is refused wherever it comes from: there is no silent fallback.
"""

import argparse
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CATALOG = json.loads(Path(__file__).with_name("messages.json").read_text(encoding="utf-8"))
SUPPORTED: tuple[str, ...] = tuple(CATALOG["languages"])
DEFAULT = "pt-BR"
INSTANCE = "DSGEOREF_LANGUAGE"


class LanguageError(Exception):
    def __init__(self, value: str, source: str) -> None:
        super().__init__(value)
        self.value, self.source = value, source


@dataclass(frozen=True)
class Messages:
    language: str

    def __call__(self, key: str, **values: Any) -> str:
        return str(CATALOG["messages"][key][self.language]).format(**values)

    def argparse(self, text: str) -> str:
        return str(CATALOG["argparse"].get(text, {}).get(self.language, text))


def preference_path(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME", "~")).expanduser() / ".config")
    return Path(base) / "dsgeorref" / "cli.json"


def _flag(argv: Sequence[str]) -> str | None:
    for index, value in enumerate(argv):
        if value == "--lang" and index + 1 < len(argv):
            return argv[index + 1]
        if value.startswith("--lang="):
            return value.partition("=")[2]
    return None


def _preference(env: Mapping[str, str]) -> str | None:
    path = preference_path(env)
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("language")
    except FileNotFoundError:
        return None
    except (OSError, ValueError, AttributeError):
        raise LanguageError(str(path), "user") from None
    return None if value is None else str(value)


def resolve(argv: Sequence[str], env: Mapping[str, str]) -> tuple[str, str]:
    """(language, source): --lang, then the user's preference, then the installation."""
    for source, value in (
        ("flag", _flag(argv)),
        ("user", _preference(env)),
        ("instance", env.get(INSTANCE) or None),
    ):
        if value is not None:
            if value not in SUPPORTED:
                raise LanguageError(value, source)
            return value, source
    return DEFAULT, "default"


def keep(env: Mapping[str, str], language: str) -> Path:
    """Write the user's preference with owner-only permissions."""
    if language not in SUPPORTED:
        raise LanguageError(language, "flag")
    path = preference_path(env)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW  # never write through a link
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"language": language}, handle)
    return path


def localize_argparse(messages: Messages) -> None:
    """argparse looks its strings up through gettext at call time: route them here."""
    module: Any = argparse
    module._ = messages.argparse
    module.ngettext = lambda one, many, n: messages.argparse(one if n == 1 else many)
