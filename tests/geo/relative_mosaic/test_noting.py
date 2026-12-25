"""The photos the adjusted mosaic could not place, by what is written on them (EPIC-099 Lote 4,
ADR-076 D5)."""

import hashlib
import json
from math import cos, hypot, radians, sin
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.relative_mosaic.adapters.noting_command import (
    notes_file,
    parse_noting_profile,
)
from dsgeorref_geo.contexts.relative_mosaic.domain import naming, noting
from dsgeorref_geo.contexts.relative_mosaic.domain.profile import MosaicError
from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts/contexts/relative_mosaic/geo/mosaico-relativo"
PROFILE = ROOT / "infra/mosaic-profiles/anotacoes-0.1.0.json"
CRS, WEST, NORTH = "EPSG:31981", 700_000.0, 7_700_000.0
PX, GSD = 5000, 2.5
TURN = radians(7.0)
NAMES = {f"foto-{r}{c}": (r, c) for r in range(3) for c in range(6)}


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _number(name: str) -> str:
    row, column = NAMES[name]
    return str(61000 + 100 * row + column)


def _centre(name: str) -> tuple[float, float]:
    """Strips 8 km apart; the photos of one, 4 km."""
    row, column = NAMES[name]
    return WEST + 4000.0 * column, NORTH - 8000.0 * row


def _written(name: str, other: str) -> dict[str, Any]:
    """The other's number halfway to its centre, in the pixels of this photo."""
    (x, y), (a, b) = _centre(name), _centre(other)
    east, north = (a - x) / 2, (b - y) / 2
    right = (cos(TURN) * east + sin(TURN) * north) / GSD
    up = (-sin(TURN) * east + cos(TURN) * north) / GSD
    return {"text": _number(other), "score": 0.9, "at": [PX / 2 + right, PX / 2 - up]}


def _to_ground(name: str) -> list[list[float]]:
    x, y = _centre(name)
    c, s, half = GSD * cos(TURN), GSD * sin(TURN), PX / 2
    return [[c, s, x - half * (c + s)], [s, -c, y - half * (s - c)], [0.0, 0.0, 1.0]]


def _notes(folder: Path, around: dict[str, list[dict[str, Any]]]) -> Path:
    """Each photo with its own number in the corner and what is written around, read twice."""
    folder.mkdir(parents=True)
    for name in NAMES:
        own = {"text": _number(name), "score": 0.9, "at": [250.0, 200.0]}
        document = {
            "photo": {"name": name, "sha256": _sha(name), "width": PX, "height": PX},
            "readings": 2 * [own, *around.get(name, [])],
        }
        (folder / f"{name}.json").write_text(json.dumps(document), encoding="utf-8")
    return folder


def _sha(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def _lot(folder: Path, missing: list[str]) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    mosaic, adjusted = folder / "mosaico-relativo.json", folder / "ajuste.json"
    photos = [{"name": n, "sha256": _sha(n), "width": PX, "height": PX} for n in NAMES]
    document = {"schema_version": "1.2.0", "photos": photos}
    mosaic.write_text(json.dumps(document), encoding="utf-8")
    rows = [
        {"name": n, "to_ground": _to_ground(n), "uncertainty_m": 20.0}
        for n in NAMES
        if n not in missing
    ]
    done = {
        "role": "bootstrap",
        "crs": CRS,
        "mosaic": {"sha256": hashlib.sha256(mosaic.read_bytes()).hexdigest()},
        "photos": rows,
        "suggestions": [],
        "without_suggestion": [{"name": n, "reason": "no_anchor"} for n in missing],
    }
    adjusted.write_text(json.dumps(done), encoding="utf-8")
    return mosaic, adjusted


def _run(
    folder: Path, missing: list[str], around: dict[str, list[dict[str, Any]]], names: Any = None
) -> tuple[dict[str, Any], int, dict[str, Any]]:
    mosaic, adjusted = _lot(folder, missing)
    options = {
        "adjusted": str(adjusted),
        "notes": str(_notes(folder / "anotacoes", around)),
        "profile": str(PROFILE),
        "out": str(folder / "anotado.json"),
        "names": None,
    }
    if names is not None:
        options["names"] = str(folder / "nomes.json")
        (folder / "nomes.json").write_text(json.dumps({"photos": names}), encoding="utf-8")
    report, code = notes_file(mosaic, options)
    document = _json(folder / "anotado.json")
    jsonschema.validate(document, _json(CONTRACT / "noted-positions.schema.json"))
    return report, code, document


def _off(suggestion: dict[str, Any]) -> float:
    to = Transformer.from_crs(4674, CRS, always_xy=True)
    x, y = to.transform(suggestion["longitude"], suggestion["latitude"])
    east, north = _centre(suggestion["name"])
    return hypot(x - east, y - north)


def test_a_photo_is_placed_by_the_numbers_written_on_it_and_on_the_others(tmp_path: Path) -> None:
    lost = "foto-12"
    around = {
        lost: [_written(lost, "foto-02"), _written(lost, "foto-22")],
        "foto-02": [_written("foto-02", lost)],
        "foto-01": [_written("foto-01", "foto-11")],
        "foto-03": [_written("foto-03", "foto-13")],
        "foto-04": [_written("foto-04", "foto-14")],
    }
    report, code, document = _run(tmp_path, [lost], around)
    (found,) = document["suggestions"]
    assert code == 0 and found["by"] == "numbers" and _off(found) < 5
    assert found["turn_deg"] == pytest.approx(-7.0, abs=0.1)
    assert 1000 <= found["uncertainty_m"] < 1100 and document["role"] == "bootstrap"
    assert report["read"]["stretch"] == pytest.approx(2.0, abs=0.01)


def test_one_number_misread_leaves_and_one_alone_never_places(tmp_path: Path) -> None:
    lost = "foto-12"
    wrong = _written(lost, "foto-02") | {"text": _number("foto-25")}
    good = [_written(lost, o) for o in ("foto-22", "foto-01", "foto-03")]
    _, code, document = _run(tmp_path / "a", [lost], {lost: [*good, wrong]})
    assert code == 0 and _off(document["suggestions"][0]) < 5
    # alone, a wrong one would put the photo kilometres away; so neither does a right one. With
    # the photos beside it also missing, nothing is left to say where it is
    strip = ["foto-10", "foto-11", lost, "foto-13", "foto-14", "foto-15"]
    _, code, document = _run(tmp_path / "b", strip, {lost: [wrong]})
    assert code == 3 and document["suggestions"] == []
    # two that contradict each other say nothing either
    _, code, document = _run(tmp_path / "c", strip, {lost: [wrong, good[0]]})
    assert code == 3 and document["suggestions"] == []


def test_a_photo_with_no_note_goes_between_the_ones_beside_it(tmp_path: Path) -> None:
    _, code, document = _run(tmp_path / "a", ["foto-12", "foto-13"], {})
    first, second = document["suggestions"]
    assert code == 0 and {first["by"], second["by"]} == {"between"}
    assert _off(first) < 5 and _off(second) < 5
    # at the end of the strip there is only one side, and the next number is another strip
    _, code, document = _run(tmp_path / "b", ["foto-15"], {})
    assert code == 3 and document["without_suggestion"][0]["name"] == "foto-15"


def _terms(lost: str, away: float = 0.0) -> list[dict[str, Any]]:
    """Two names written on the photo, each with its place and another far off."""
    to = Transformer.from_crs(CRS, 4674, always_xy=True)
    x, y = _centre(lost)
    rows = []
    for k, (u, v) in enumerate(((-0.3, -0.2), (0.3, 0.25))):
        right, up = u * PX * GSD, -v * PX * GSD
        east = x + cos(TURN) * right - sin(TURN) * up + (away if k else 0.0)
        north = y + sin(TURN) * right + cos(TURN) * up
        there = [*to.transform(east, north), f"nome {k}", "Rio"]
        far = [there[0] + 3 + 2 * k, there[1] - 2, f"nome {k}", "Rio"]
        rows.append({"text": f"NOME {k}", "score": 0.9, "at": [u, v], "places": [there, far]})
    return rows


def test_names_place_a_photo_only_when_two_agree_and_nowhere_else(tmp_path: Path) -> None:
    lost, strip = "foto-15", ["foto-15"]
    names = [{"name": lost, "terms": _terms(lost)}]
    _, code, document = _run(tmp_path / "a", strip, {}, names)
    (found,) = document["suggestions"]
    assert code == 0 and found["by"] == "names" and _off(found) < 100
    assert found["turn_deg"] == pytest.approx(-7.0, abs=1.5) and found["uncertainty_m"] == 2500
    side = (PX * GSD, PX * GSD)
    terms = _terms(lost)
    assert naming.placed(terms[:1], side, 2500) is None
    assert naming.placed(_terms(lost, away=40_000), side, 2500) is None
    # the same two names as near each other somewhere else: who knows which
    twin = [t | {"places": [*t["places"], _moved(t["places"][0])]} for t in terms]
    assert naming.placed(twin, side, 2500) is None


def _moved(place: list[Any]) -> list[Any]:
    return [place[0] + 5, place[1], *place[2:]]


def test_what_was_only_suggested_is_no_ground_for_the_others(tmp_path: Path) -> None:
    mosaic, adjusted = _lot(tmp_path, ["foto-12"])
    document = _json(adjusted)
    rows = [{"name": p["name"]} for p in document["photos"]]
    document["suggestions"] = rows  # every photo unsettled
    adjusted.write_text(json.dumps(document), encoding="utf-8")
    options = {"adjusted": str(adjusted), "notes": str(tmp_path), "profile": str(PROFILE)}
    report, code = notes_file(mosaic, options | {"out": str(tmp_path / "x.json")})
    assert code == 1 and "nenhuma foto" in report["problems"][0]
    # an adjustment of another mosaic, and a file already there
    mosaic.write_text(mosaic.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert notes_file(mosaic, options | {"out": str(tmp_path / "x.json")})[1] == 1
    assert notes_file(mosaic, options | {"out": str(adjusted)})[1] == 1


def test_a_reading_of_another_photo_is_refused(tmp_path: Path) -> None:
    mosaic, adjusted = _lot(tmp_path, ["foto-12"])
    folder = _notes(tmp_path / "anotacoes", {})
    options = {"adjusted": str(adjusted), "notes": str(folder), "profile": str(PROFILE)}
    options["out"] = str(tmp_path / "x.json")
    path = folder / "foto-03.json"
    path.write_text(path.read_text(encoding="utf-8").replace(_sha("foto-03"), "b" * 64))
    report, code = notes_file(mosaic, options)
    assert code == 1 and "foto-03" in report["problems"][0]
    for file in folder.iterdir():
        file.unlink()
    # nothing could be read: no photo is placed, and the lot goes on
    report, code = notes_file(mosaic, options)
    assert code == 3 and report["without_suggestion"][0]["name"] == "foto-12"


def test_a_number_counts_when_two_passes_read_the_same() -> None:
    photo = {"name": "a", "width": 1000, "height": 1000}
    at = [500.0, 950.0]
    rows = [("61010", [40.0, 40.0]), ("61010", [41.0, 42.0]), ("61 020", at), ("61020", at),
            ("61030", [950.0, 500.0]), ("1964", at), ("616120", at)]  # fmt: skip
    readings = [{"text": t, "score": 0.9, "at": p} for t, p in rows]
    document = {"photo": photo, "readings": readings}
    note = noting.notes_of(document, 5)
    assert note.own == "61010" and note.corner == (-1, -1) and set(note.around) == {"61020"}
    assert noting.figures([document]) == 5
    tie = {"photo": photo, "readings": [*readings, *(2 * [readings[2] | {"text": "61021"}])]}
    assert noting.notes_of(tie, 5).around == {}


def test_the_profile_of_the_notes_is_checked() -> None:
    profile = _json(PROFILE)
    jsonschema.validate(profile, _json(CONTRACT / "noting-profile.schema.json"))
    assert parse_noting_profile(profile) == profile
    for change in ({"error_m": True}, {"error_m": 1}, {"schema_version": "2.0.0"}, {"x": 1}):
        with pytest.raises(MosaicError):
            parse_noting_profile(profile | change)


def test_the_proof_in_the_three_sets_has_no_photo_accepted_in_the_wrong_place() -> None:
    measured = _json(ROOT / "infra/benchmarks/mosaics/benchmark-epic-099-anotacoes.json")
    rows = measured["looked_again"]
    assert len({r["set"] for r in rows}) == 3
    for row in rows:
        assert row["accepted"] + row["reviewable"] + row["rejected"] == row["photos"]
        assert row["wrong_accepted"] == 0 and row["accepted"] > row["photos"] / 2
        assert row["centre_error_max_m"] < 100
    script = (ROOT / "infra/lots/lote-completar.ps1").read_text(encoding="utf-8")
    assert "[switch]$Ajuste" in script  # and still off: that is for the Owner to say


def test_the_photos_are_only_read_when_asked_and_when_the_adjustment_is_not_enough() -> None:
    texts = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "infra/lots").glob("*.ps1")}
    chain = ("lote-completo.ps1", "lote-entrega.ps1", "lote-cascata.ps1")
    for name in chain:
        assert '[string]$PackTexto = ""' in texts[name] and "-PackTexto $PackTexto" in texts[name]
    script = texts["lote-completar.ps1"]
    # one place asks for it, after the adjustment and before the photos are looked for again
    asked = "if ($PackTexto -and @((Ler $ajustado).without_suggestion).Count -gt 0)"
    assert script.count("Anotado $K $ajustado") == script.count(asked) == 1
    steps = [
        script.index(s) for s in ('Ops "relative-mosaic-adjust"', asked, 'Ops "lot-look-again"')
    ]
    assert steps == sorted(steps)
    # the numbers first; the names, which ask the internet, only for what they left
    reading = script[script.index("function Anotado") : script.index("function Procurar")]
    order = ("relative-mosaic-read", "relative-mosaic-notes", "if ($codigo -eq 3)")
    at = 0
    for step in (*order, "relative-mosaic-names", "--names"):
        at = reading.index(step, at)
