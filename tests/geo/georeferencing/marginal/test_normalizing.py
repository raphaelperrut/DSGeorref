"""EPIC-048 Lote 1: the text of a marginal annotation becomes a field value by pure rules
(REQ-MTD-001). A text that does not fit its field is unreadable, never guessed."""

import pytest
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg
from dsgeorref_geo.contexts.georeferencing.domain import marginal as mg


@pytest.mark.parametrize(
    ("name", "raw", "value"),
    [
        ("date", "12/05/1965", "1965-05-12"),
        ("date", "Data: 3.7.1964", "1964-07-03"),
        ("date", "1965-05-12", "1965-05-12"),
        ("date", "12 MAI 1965", "1965-05-12"),
        ("date", "maio de 1965", "1965-05"),
        ("date", "Sept. 1958", "1958-09"),
        ("time", "10h35", "10:35"),
        ("time", "HORA 9:05:30", "09:05:30"),
        ("focal_length_mm", "f = 152,40 mm", 152.4),
        ("focal_length_mm", "152.40", 152.4),
        ("focal_length_mm", '6"', 152.4),
        ("focal_length_mm", "15,24 cm", 152.4),
        ("altitude_m", "H 9.100 m", 9100.0),
        ("altitude_m", "30000 ft", 9144.0),
        ("altitude_m", "3,5 km", 3500.0),
        ("altitude_m", "1.500,5 m", 1500.5),
        ("scale", "1:60.000", 60000),
        ("scale", "ESC 1/25000", 25000),
        ("scale", "1 : 8 000", 8000),
        ("scale", "1:60,000", 60000),
        ("photo_number", "  N°   0123 ", "N° 0123"),
        ("roll", "R-12", "R-12"),
        ("flight_line", "FX 07", "FX 07"),
        ("project", "AST-10 / Cruzeiro", "AST-10 / Cruzeiro"),
        ("free_text", "SERVIÇO   AEROFOTOGRAMÉTRICO", "SERVIÇO AEROFOTOGRAMÉTRICO"),
    ],
)
def test_texts_normalize(name: str, raw: str, value: object) -> None:
    assert mg.normalize(name, raw) == value
    mg.check_value(name, value)  # what the rules give is a value the contract accepts


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        ("date", "12.5.65"),  # two-digit year: which century?
        ("date", "31/02/1965"),
        ("date", "12/05/0965"),  # no year starts with 0
        ("date", "12/5/196"),
        ("date", "sem data"),
        ("time", "25:10"),
        ("time", "dez e meia"),
        ("focal_length_mm", "f = 15 mm"),
        ("focal_length_mm", "focal"),
        ("altitude_m", "0 m"),
        ("scale", "60.000"),  # no 1:
        ("scale", "1:100"),
        ("photo_number", " -- "),
        ("roll", ""),
        ("free_text", "x" * 501),
    ],
)
def test_texts_that_do_not_fit_are_unreadable(name: str, raw: str) -> None:
    with pytest.raises(mg.Unreadable):
        mg.normalize(name, raw)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("scale", 60000.0),
        ("scale", True),
        ("focal_length_mm", "152.4"),
        ("altitude_m", float("nan")),
        ("date", "12/05/1965"),  # a value is already normalized
        ("time", "9:05"),
        ("project", " AST-10"),
    ],
)
def test_values_out_of_the_normal_form_are_refused(name: str, value: object) -> None:
    with pytest.raises(mg.Unreadable):
        mg.check_value(name, value)


def test_an_unknown_field_is_an_error() -> None:
    with pytest.raises(hg.GeoreferencingError) as raised:
        mg.normalize("heading", "45")
    assert not isinstance(raised.value, mg.Unreadable)
