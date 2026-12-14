"""EPIC-054 Lote 2: the clue of each source and their gathering (ADR-064, D2)."""

import json
from pathlib import Path

import pytest
from dsgeorref_geo.contexts.reference_discovery.domain import provisional as pc
from dsgeorref_geo.contexts.reference_discovery.domain.provisional import clues

ROOT = Path(__file__).resolve().parents[4]
PROFILE = pc.parse_profile(
    json.loads(
        (
            ROOT / "contracts/contexts/reference_discovery/geo/componentes-provisorios"
            "/examples/provisional-components-profile.example.json"
        ).read_text("utf-8")
    )
)


def read(**fields: tuple[str, float]) -> dict[str, pc.Reading]:
    return {k: pc.Reading(pc.comparable(k, v), c) for k, (v, c) in fields.items()}


@pytest.mark.parametrize(
    ("a", "b", "value"),
    [
        ("Voo-usaf-03709.tif", "Voo-usaf-03710.tif", 1.0),
        ("Voo-usaf-03709.tif", "VOO-USAF-03711.TIF", 0.5),
        ("Voo-usaf-03709.tif", "Voo-usaf-03712.tif", None),  # beyond max_gap
        ("Voo-usaf-03709.tif", "Voo-usaf-03709.tif", None),  # gap 0
        ("Voo-usaf-03709.tif", "Voo-rc10-03710.tif", None),  # another prefix
        ("faixa-a-alvo-1.tif", "faixa-a-alvo-2.jpg", None),  # another suffix
        ("sem-numero.tif", "sem-numero.tif", None),
        ("Voo-usaf-03709 (2).tif", "Voo-usaf-03710 (3).tif", 1.0),  # copies' marks
        ("Voo-usaf-03709 (2).tif", "Voo-usaf-03710.tif", 1.0),
        ("Voo-usaf-11795 (3).tif", "Voo-usaf-11797.tif", 0.5),
        ("Voo-usaf-03709.tif", "Voo-usaf-03709 (2).tif", 1.0),  # the photo and its copy
        ("Voo-usaf-03709 (2).tif", "Voo-usaf-03709 (3).tif", 1.0),
        ("Voo-usaf-03709 (2).tif", "Voo-usaf-03709 (2).tif", None),  # one name: no pair
    ],
)
def test_the_sequence_of_file_names(a: str, b: str, value: float | None) -> None:
    found = clues.sequence_clue(a, b, 2)
    assert (found and found.value) == value


def test_metadata_numbers_lines_and_conflicts() -> None:
    a = read(photo_number=("N° 0102", 0.9), flight_line=("FX 07", 0.8))
    near = read(photo_number=("0103", 0.7), flight_line=("FAIXA 7", 1.0))
    assert clues.metadata_clue(a, near, 2) == pc.Clue("metadata", 0.7, False, "fotos a 1")
    far = read(photo_number=("0110", 1.0), flight_line=("7", 1.0))
    assert clues.metadata_clue(a, far, 2) is None  # same line, far apart: not neighbours
    line = read(flight_line=("Faixa 07", 0.6))
    assert clues.metadata_clue(a, line, 2) == pc.Clue("metadata", 0.3, False, "mesma faixa")
    other = read(photo_number=("0103", 1.0), flight_line=("FX 08", 0.9))
    found = clues.metadata_clue(a, other, 2)
    assert found is not None and found.conflict and found.value == 0.0
    day = read(date=("1965-05-12", 1.0))
    assert not clues.metadata_clue(day, read(date=("1965-05", 1.0)), 2)  # same month
    assert clues.metadata_clue(day, read(date=("1965-06-02", 1.0)), 2).conflict  # type: ignore[union-attr]
    assert clues.metadata_clue(read(roll=("R-12", 1.0)), read(roll=("12", 1.0)), 2) is None


def test_probable_areas() -> None:
    box = ("EPSG:32723", (0.0, 0.0, 100.0, 100.0))
    assert clues.footprint_clue(box, ("EPSG:32723", (60.0, 0.0, 160.0, 100.0))).value == 0.4  # type: ignore[union-attr]
    assert clues.footprint_clue(box, ("EPSG:32723", (10.0, 10.0, 20.0, 20.0))).value == 1.0  # type: ignore[union-attr]
    assert clues.footprint_clue(box, ("EPSG:32723", (100.0, 0.0, 200.0, 100.0))) is None
    assert clues.footprint_clue(box, ("EPSG:32724", (0.0, 0.0, 100.0, 100.0))) is None


def test_the_visual_budget_goes_to_the_best_pairs_first() -> None:
    photos = [pc.Photo(n, n, f"f-{n}.tif") for n in ("01", "02", "03", "04", "09")]
    areas = dict.fromkeys(("01", "02"), ("EPSG:32723", (0.0, 0.0, 100.0, 100.0)))
    known = pc.Known({}, areas)
    asked: list[tuple[str, str]] = []

    def similar(a: str, b: str) -> float:
        asked.append((a, b))
        return 0.9

    profile = PROFILE.__class__(**{**PROFILE.__dict__, "visual_budget": 2})
    links, budget = pc.gather(photos, known, profile, similar)
    assert asked == [("01", "02"), ("02", "03")]  # 01-02 first: sequence and areas
    assert budget == {"visual_examined": 2, "visual_not_examined": 3}
    assert {(k.a, k.b) for k in links} == {
        ("01", "02"),
        ("01", "03"),
        ("02", "03"),
        ("02", "04"),
        ("03", "04"),
    }
    joined = [k for k in links if profile.joins(k)]
    # 02-03 has the sequence and a look (0.39): two sources, still under the threshold.
    assert [(k.a, k.b) for k in joined] == [("01", "02")]
    _, none = pc.gather(photos, known, profile, None)
    assert none == {"visual_examined": 0, "visual_not_examined": 5}


def test_the_profile_in_infra_is_the_example() -> None:
    infra = ROOT / "infra/discovery-profiles/componentes-provisorios-0.1.0.json"
    assert pc.parse_profile(json.loads(infra.read_text("utf-8"))) == PROFILE


def test_profile_0_2_0_is_the_one_the_benchmark_measured() -> None:
    """EPIC-054 Lote 4b: the Owner's threshold of 0.40 (14/12/2026), measured on the AST-10;
    the benchmark cites both profiles by SHA-256."""
    import hashlib

    path = ROOT / "infra/discovery-profiles/componentes-provisorios-0.2.0.json"
    profile = pc.parse_profile(json.loads(path.read_text("utf-8")))
    assert profile.threshold == 0.4 and profile.weights == PROFILE.weights
    benchmark = json.loads(
        (
            ROOT / "infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-054-componentes.json"
        ).read_text("utf-8")
    )
    for version, cited in benchmark["profiles"].items():
        data = (ROOT / cited["path"]).read_bytes()
        assert cited["sha256"] == hashlib.sha256(data).hexdigest(), version
    measured = benchmark["partitions"]["development"]["profile_0_2_0_same_clues"]
    assert measured["components"]["purity"] == 1.0
    assert all(
        not p["profile_0_2_0_same_clues"]["different_strips_together"]
        for p in benchmark["partitions"].values()
    )
