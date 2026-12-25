"""The names written on the photos, asked of the gazetteer of the IBGE (EPIC-099 Lote 4, ADR-076
D5). Nothing leaves the test."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote

import jsonschema
import pytest
from dsgeorref_geo.contexts.reference_discovery.adapters import place_names
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.addresses import Refused
from dsgeorref_geo.contexts.reference_discovery.domain.place_names import (
    names_in,
    own_name,
    places_of,
)

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
POLICY = ROOT / "infra/sources/ibge-bngb/egress-policy.json"
SCHEMA = (
    ROOT / "contracts/contexts/reference_discovery/geo/nomes-geograficos/place-names.schema.json"
)


def _notes(name: str, words: list[tuple[str, float]]) -> dict[str, Any]:
    readings = [{"text": t, "score": s, "at": [250.0, 750.0]} for t, s in words]
    return {"photo": {"name": name, "width": 1000, "height": 1000}, "readings": readings}


def _feature(name: str, longitude: float = -54.9, latitude: float = -20.2) -> dict[str, Any]:
    row = {"nomeGeografico": name, "classe": "Rio", "longitude": longitude, "latitude": latitude}
    return {"properties": row}


def test_only_sure_names_of_places_are_asked_each_once() -> None:
    assert own_name("Cór. do Ceroula") == "COR CEROULA" and own_name("Faz. São João") == "SAO JOAO"
    words = [("CORREGO CEROULA", 0.9), ("CEROULA", 0.95), ("61959", 0.99), ("FAZENDA", 0.99),
             ("Formiga", 0.5), ("Rio Sul", 0.9), ("AQUIDAUANA", 0.8)]  # fmt: skip
    found = names_in(_notes("a", words))
    assert [t["text"] for t in found] == ["CEROULA", "AQUIDAUANA"]
    assert found[0]["at"] == [-0.25, 0.25]


def test_a_place_that_only_contains_the_name_is_not_it() -> None:
    names = ("Córrego Ceroula", "Ribeirão Ceroula de Baixo", "Córrego Ceroula")
    answer = {"features": [_feature(n) for n in names]}
    assert places_of("CEROULA", answer) == [[-54.9, -20.2, "Córrego Ceroula", "Rio"]]
    empty = _feature("Ceroula") | {}
    empty["properties"]["longitude"] = None
    assert places_of("CEROULA", {"features": [empty]}) == []


def test_each_name_is_asked_once_and_a_silent_gazetteer_stops_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def fetch(url: str, policy: Any, hosts: frozenset[str], folder: Path, resolver: Any) -> Any:
        name = unquote(url.split("/padrao/")[1].split("/")[0])
        asked.append(name)
        assert hosts == {"servicodados.ibge.gov.br"} and policy.mode == "restricted"
        if name == "AQUIDAUANA":
            raise Refused("timeout", "sem resposta")
        path = folder / name
        path.write_text(json.dumps({"features": [_feature("Córrego Ceroula")]}), encoding="utf-8")
        return SimpleNamespace(path=path)

    monkeypatch.setattr(place_names, "fetch", fetch)
    for name, words in (("a", ["CEROULA", "AQUIDAUANA"]), ("b", ["CEROULA"]), ("c", ["CEROULA"])):
        text = json.dumps(_notes(name, [(w, 0.9) for w in words]))
        (tmp_path / f"{name}.json").write_text(text, encoding="utf-8")
    left = tmp_path / "numeros.json"
    rows = [{"name": n, "reason": "no_anchor"} for n in ("b", "a", "nunca-lida")]
    left.write_text(json.dumps({"without_suggestion": rows}), encoding="utf-8")
    out = tmp_path / "nomes.json"
    options = {"notes": str(tmp_path), "policy": str(POLICY), "out": str(out)}
    report, code = place_names.names_file(left, options)
    assert code == 3 and list(report["problems"]) == ["AQUIDAUANA"]
    assert asked == ["AQUIDAUANA", "CEROULA"]  # not "c": it has a place
    document = json.loads(out.read_text(encoding="utf-8"))
    jsonschema.validate(document, json.loads(SCHEMA.read_text(encoding="utf-8")))
    assert [p["name"] for p in document["photos"]] == ["a", "b"] and "IBGE" in document["source"]
    assert [len(t["places"]) for t in document["photos"][0]["terms"]] == [1, 0]
    assert place_names.names_file(left, options)[1] == 1  # never overwritten
    other = json.loads(POLICY.read_text(encoding="utf-8")) | {"allowed_providers": ["inpe-bdc"]}
    (tmp_path / "politica.json").write_text(json.dumps(other), encoding="utf-8")
    options |= {"policy": str(tmp_path / "politica.json"), "out": str(tmp_path / "x.json")}
    assert place_names.names_file(left, options)[1] == 1 and len(asked) == 2
