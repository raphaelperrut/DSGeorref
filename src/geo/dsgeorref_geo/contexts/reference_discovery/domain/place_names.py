"""The names of places in what was read on a photo, and their places in the gazetteer of the
IBGE, the BNGB (EPIC-099 Lote 4, ADR-076 D5)."""

import re
import unicodedata
from collections.abc import Mapping
from difflib import SequenceMatcher
from typing import Any

KINDS = (  # what kind of place it is, not its name
    "ACUDE AFLUENTE BAIRRO CAB CABECEIRA CAPELA CASA CEMITERIO COLONIA COOPERATIVA CORREGO CORR "
    "DA DAS DE DESABITADA DO DOS EM ESCOLA ESCRITORIO ESTACAO ESTRADA FAZ FAZENDA FOTO FX LAGOA "
    "LIMITE LIMITES MUNICIPAL MUNICIPAIS PARADA PEDREIRA PONTE RIB RIBEIRAO RIO ROCA SEDE SERRA "
    "SITIO TURMA VAU VILA"
)
GENERIC = frozenset(KINDS.split())
SURE = 0.7
LETTERS = 5
ALIKE = 0.9
MOST = 25


def plain(text: str) -> str:
    """Capitals, without accents, digits or signs."""
    base = unicodedata.normalize("NFD", text.replace("ß", "ss")).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^A-Z ]+", " ", base.upper()).split())


def own_name(text: str) -> str:
    """What is left of a name without what kind of place it is."""
    return " ".join(w for w in plain(text).split() if w not in GENERIC)


def names_in(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The surest names read on a photo, each once, with where it is written (fractions of the
    photo from its centre)."""
    width, height = document["photo"]["width"], document["photo"]["height"]
    best: dict[str, dict[str, Any]] = {}
    for reading in sorted(document["readings"], key=lambda r: -r["score"]):
        name = own_name(reading["text"])
        if reading["score"] < SURE or max(map(len, name.split()), default=0) < LETTERS:
            continue
        if any(name in known or known in name for known in best):
            continue
        at = [round(reading["at"][0] / width - 0.5, 4), round(reading["at"][1] / height - 0.5, 4)]
        best[name] = {"text": name, "score": reading["score"], "at": at}
    return list(best.values())[:MOST]


def places_of(name: str, answer: Any) -> list[list[Any]]:
    """Longitude, latitude, name and class of the places in the gazetteer's answer that have
    this name, and not only contain it."""
    found: dict[tuple[float, float], list[Any]] = {}
    for feature in answer["features"]:
        row = feature["properties"]
        called = own_name(str(row["nomeGeografico"]))
        if SequenceMatcher(None, name, called).ratio() < ALIKE:
            continue
        if row["longitude"] is not None and row["latitude"] is not None:
            at = float(row["longitude"]), float(row["latitude"])
            found.setdefault(at, [*at, str(row["nomeGeografico"]), str(row["classe"])])
    return [found[at] for at in sorted(found)]
