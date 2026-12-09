"""EPIC-048 Lote 2: which field a line read from a margin speaks of (REQ-MTD-001). Pure
rules; a span that does not normalize is still proposed, raw, never guessed."""

from dsgeorref_geo.contexts.georeferencing.domain import marginal as mg


def _read(*texts: str, confidence: float = 0.8) -> list[tuple[str, str]]:
    lines = [mg.Line(text, confidence) for text in texts]
    return [(p.name, p.raw) for p in mg.recognize([("r001", lines)])]


def test_a_stamp_gives_its_fields() -> None:
    assert _read(
        "ESC 1:60.000  FOTO 0123  FX 07",
        "12 MAI 1965  10h35",
        "ROLO R-12  PROJETO AST-10",
        "f = 152,40 mm  H 9.100 m",
    ) == [
        ("photo_number", "0123"),
        ("roll", "R-12"),
        ("flight_line", "07"),
        ("project", "AST-10"),
        ("date", "12 MAI 1965"),
        ("time", "10h35"),
        ("focal_length_mm", "152,40 mm"),
        ("altitude_m", "9.100 m"),
        ("scale", "1:60.000"),
        ("free_text", "ESC"),
    ]


def test_a_scale_is_never_read_as_a_time() -> None:
    assert _read("1:25 000") == [("scale", "1:25 000")]
    assert _read("12 NOV 1965") == [("date", "12 NOV 1965")]  # NOV is no "Nº V"


def test_numbers_need_their_unit_or_keyword() -> None:
    assert _read("152 mm") == [("focal_length_mm", "152 mm")]
    assert _read("30000 ft") == [("altitude_m", "30000 ft")]
    assert _read("0123 4567") == [("free_text", "0123 4567")]  # no keyword: free text


def test_noise_and_repeats() -> None:
    assert _read("+ x") == []  # a fiducial cross is no text
    assert _read("FOTO 12", confidence=0.1) == []  # under the confidence floor
    found = mg.recognize(
        [
            ("r001", [mg.Line("FOTO 12", 0.5)]),
            ("r002", [mg.Line("FOTO 13", 0.9)]),
        ]
    )
    assert [(p.name, p.raw, p.region) for p in found] == [
        ("photo_number", "13", "r002"),  # the most confident reading
        ("free_text", "12", "r001"),  # the other one is kept, as free text
    ]


def test_an_unreadable_span_is_proposed_raw() -> None:
    found = mg.recognize([("r001", [mg.Line("DATA 12.5.65", 0.7)])])
    assert [(p.name, p.raw) for p in found] == [("date", "12.5.65"), ("free_text", "DATA")]
    read = mg.entry("date", "12.5.65", 0.7, mg.method("ocr", "t", "1"), "r001")
    assert read["value"] is None and "século" in read["problem"]
