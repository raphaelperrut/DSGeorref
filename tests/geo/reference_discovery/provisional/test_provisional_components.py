"""EPIC-054 Lote 1: provisional spatial components (ADR-064, REQ-DIS-001).

Six synthetic photos: f-001 to f-003 on one strip, f-004 to f-006 on another flight.
- f-001/f-002: name sequence and probable areas agree, they join;
- f-001/f-003: only the sequence (gap 2), no join;
- f-002/f-003: sequence and metadata agree, they join;
- f-003/f-004: consecutive names, but the metadata reads another flight: a conflict;
- f-004/f-005: sequence, metadata and thumbnails agree, they join;
- f-005/f-006: only the sequence, no join; a person merges them in the example.
"""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.reference_discovery.domain import graph as g
from dsgeorref_geo.contexts.reference_discovery.domain import provisional as p

ROOT = Path(__file__).resolve().parents[4]
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/componentes-provisorios"
EXAMPLE = CONTRACT / "examples/provisional-components.example.json"


def load(name: str) -> Any:
    return json.loads((CONTRACT / name).read_text("utf-8"))


PROFILE = p.parse_profile(load("examples/provisional-components-profile.example.json"))
PHOTOS = tuple(p.Photo(f"f-00{i}", f"asset-f-00{i}", f"foto-00{i}.tif") for i in range(1, 7))
HEAD = {
    "components_id": "teste",
    "created_at": "2026-12-14",
    "input": {"kind": "manifest", "sha256": "a" * 64},
    "previous": None,
    "profile_sha256": "b" * 64,
    "budget": {"visual_examined": 0, "visual_not_examined": 0},
}


def clue(source: str, value: float = 1.0, conflict: bool = False) -> p.Clue:
    return p.Clue(source, value, conflict, "teste")


LINKS = (
    p.Link("f-001", "f-002", (clue("sequence"), clue("footprint", 0.8))),
    p.Link("f-001", "f-003", (clue("sequence", 0.5),)),
    p.Link("f-002", "f-003", (clue("sequence"), clue("metadata"))),
    p.Link("f-003", "f-004", (clue("sequence"), clue("metadata", 0.0, True))),
    p.Link("f-004", "f-005", (clue("sequence"), clue("metadata"), clue("visual", 0.6))),
    p.Link("f-005", "f-006", (clue("sequence"),)),
)


def made(fixes: tuple[p.Correction, ...] = ()) -> dict[str, Any]:
    return p.components_document(HEAD, PROFILE, PHOTOS, LINKS, fixes)


def nodes(document: dict[str, Any]) -> list[list[str]]:
    return [c["nodes"] for c in document["components"]]


def fix(kind: str, nodes_: tuple[str, ...], to: str | None = None) -> p.Correction:
    return p.Correction(kind, nodes_, to, "raphaelperrut", "2026-12-14", "conferido no QGIS")


def test_provisional_components_never_create_operational_edge() -> None:
    """REQ-DIS-001: however strong, a provisional link is a hint and never an edge of the
    reference graph (ADR-063), nor a seed, a verdict or an acceptance."""
    document = made()
    strong = document["links"][4]
    assert strong["joins"] and strong["score"] >= PROFILE.threshold
    assert document["provisional"] is True
    assert not {"edges", "seeds", "verdicts", "resolution"} & set(document)
    assert all(set(c) == {"component_id", "nodes"} for c in document["components"])
    # The graph refuses the provisional document, and any edge taken from a link.
    with pytest.raises(g.GraphError):
        g.parse_graph(document)
    photos = [g.Node(n, f"foto-{n}", "c" * 64, "d" * 64, "rejected") for n in ("f-004", "f-005")]
    seed = g.Edge("f-005->ref", "seed", "f-005", "external:cbers", "verified", "x", "sgv_accepted")
    for edge in (
        g.Edge("f-004->f-005", "provisional", "f-004", "f-005", "verified", "provisional"),
        g.Edge("f-004->f-005", "intra", "f-004", "f-005", "verified", "provisional"),
        g.Edge("f-004->f-005", "intra", "f-004", "f-005", "verified", "score 0.76"),
    ):
        with pytest.raises(g.GraphError):
            g.graph_document(
                {"graph_id": "x", "created_at": "x", "run": {}, "previous": None},
                g.GraphProfile(),
                photos,
                [seed, edge],
                {},
            )
    raw = {"edge_id": "e", "kind": "provisional", "state": "verified", "reason": "provisional"}
    with pytest.raises(g.GraphError, match="provisório"):
        g.document._edge(raw)  # type: ignore[attr-defined]


def test_two_sources_must_agree_and_a_conflict_keeps_photos_apart() -> None:
    document = made()
    joins = {(k["a"], k["b"]): (k["score"], k["joins"]) for k in document["links"]}
    assert joins[("f-001", "f-002")] == (0.54, True)
    assert joins[("f-001", "f-003")] == (0.15, False)
    assert joins[("f-003", "f-004")] == (0.3, False)  # another flight: never joined
    assert joins[("f-005", "f-006")] == (0.3, False)  # one source alone does not join
    assert nodes(document) == [["f-001", "f-002", "f-003"], ["f-004", "f-005"], ["f-006"]]
    # Even with every other source at its strongest, a conflict keeps the pair apart.
    full = p.Link("f-003", "f-004", tuple(clue(s) for s in ("sequence", "footprint", "visual")))
    conflicted = replace(full, clues=(*full.clues, clue("metadata", 0.0, True)))
    assert PROFILE.joins(full) and not PROFILE.joins(conflicted)


@pytest.mark.parametrize(
    ("fixes", "expected"),
    [
        (
            (fix("merge", ("f-005", "f-006")),),
            [["f-001", "f-002", "f-003"], ["f-004", "f-005", "f-006"]],
        ),
        (
            (fix("not_neighbours", ("f-002", "f-003")),),
            [["f-001", "f-002"], ["f-003"], ["f-004", "f-005"], ["f-006"]],
        ),
        (
            (fix("split", ("f-002", "f-003")),),
            [["f-001"], ["f-002", "f-003"], ["f-004", "f-005"], ["f-006"]],
        ),
        (
            (fix("move", ("f-003",), "f-004"),),
            [["f-001", "f-002"], ["f-003", "f-004", "f-005"], ["f-006"]],
        ),
        (
            (fix("merge", ("f-003", "f-004")), fix("not_neighbours", ("f-003", "f-004"))),
            [["f-001", "f-002", "f-003"], ["f-004", "f-005"], ["f-006"]],
        ),
    ],
)
def test_a_persons_corrections_apply_in_order(
    fixes: tuple[p.Correction, ...], expected: list[list[str]]
) -> None:
    document = made(fixes)
    assert nodes(document) == expected
    assert document["corrections"][0]["by"] == "raphaelperrut"
    assert [list(c.nodes) for c in p.parse_components(document).components] == expected


@pytest.mark.parametrize(
    "bad",
    [
        lambda: fix("merge", ("f-001",)),
        lambda: fix("move", ("f-001",)),
        lambda: fix("move", ("f-001",), "f-001"),
        lambda: fix("split", ("f-001",), "f-002"),
        lambda: p.Correction("merge", ("f-001", "f-002"), None, "", "2026-12-14", "x"),
        lambda: p.Correction("swap", ("f-001", "f-002"), None, "x", "x", "x"),
        lambda: p.Link("f-002", "f-001", (clue("sequence"),)),
        lambda: p.Link("f-001", "f-002", (clue("sequence"), clue("sequence"))),
        lambda: p.Clue("metadata", 0.4, True, "x"),
        lambda: p.Clue("gps", 1.0, False, "x"),
    ],
)
def test_malformed_pieces_are_refused(bad: Any) -> None:
    with pytest.raises(p.ComponentsError):
        bad()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda w: w.update(sequence=0.5, visual=-0.1), "peso"),
        (lambda w: w.update(sequence=0.4), "somam"),
        (lambda w: w.update(sequence=0.6, footprint=0.0), "sozinha"),
    ],
)
def test_the_profile_keeps_every_source_below_the_threshold(change: Any, message: str) -> None:
    document = load("examples/provisional-components-profile.example.json")
    change(document["weights"])
    with pytest.raises(p.ComponentsError, match=message):
        p.parse_profile(document)
    with pytest.raises(p.ComponentsError, match="provisórios"):
        p.parse_profile(
            {**load("examples/provisional-components-profile.example.json"), "provisional": False}
        )


def test_the_contract_examples_are_valid_and_read_back() -> None:
    profile = load("examples/provisional-components-profile.example.json")
    jsonschema.validate(profile, load("provisional-components-profile.schema.json"))
    example = json.loads(EXAMPLE.read_text("utf-8"))
    jsonschema.validate(example, load("provisional-components.schema.json"))
    read = p.parse_components(example)
    assert [c.nodes for c in read.components] == [
        ("f-001", "f-002", "f-003"),
        ("f-004", "f-005", "f-006"),
    ]
    jsonschema.validate(made(), load("provisional-components.schema.json"))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.update(provisional=False), "provisório"),
        (lambda d: d.update(schema_version="2.0.0"), "versão"),
        (lambda d: d["links"][1].update(joins=True), "score ou junção"),
        (lambda d: d["links"][0].update(score=0.9), "score ou junção"),
        (lambda d: d["profile"].update(threshold=0.2), "sozinha"),
        (lambda d: d["components"][0]["nodes"].append("f-004"), "não conferem"),
        (lambda d: d["links"].append(dict(d["links"][0])), "repetido"),
        (lambda d: d["links"][0].update(b="f-999"), "desconhecida"),
        (lambda d: d["corrections"][0].update(to="f-001"), "errado"),
        (lambda d: d["corrections"][0].update(nodes=["f-005", "f-999"]), "desconhecida"),
        (lambda d: d["photos"].append(dict(d["photos"][0])), "repetida"),
        (lambda d: d["links"][0]["clues"][0].pop("detail"), "malformados"),
    ],
)
def test_the_reader_fails_closed(change: Any, message: str) -> None:
    document = json.loads(EXAMPLE.read_text("utf-8"))
    change(document)
    with pytest.raises(p.ComponentsError, match=message):
        p.parse_components(document)


def test_photos_kept_apart_never_meet_through_others() -> None:
    """Lote 3: a conflict (or a person's `not_neighbours`) holds for the whole component:
    x-y and y-z join, x-z are in conflict; the stronger join wins and the other is not
    made. A person's merges are always made, even across a conflict."""
    photos = tuple(p.Photo(n, n, f"{n}.tif") for n in ("x", "y", "z"))
    links = (
        p.Link("x", "y", (clue("sequence"), clue("footprint", 0.9))),
        p.Link("y", "z", (clue("sequence"), clue("footprint", 0.8))),
        p.Link("x", "z", (clue("metadata", 0.0, True),)),
    )
    groups = p.group(photos, p.joined(PROFILE, links, ()))
    assert [g.nodes for g in groups] == [("x", "y"), ("z",)]
    apart = (fix("not_neighbours", ("x", "z")),)
    assert [g.nodes for g in p.group(photos, p.joined(PROFILE, links[:2], apart))] == [
        ("x", "y"),
        ("z",),
    ]
    # The person joins y and z: done; x-z stays a conflict, so x-y is not made then.
    merged = p.group(photos, p.joined(PROFILE, links, (fix("merge", ("y", "z")),)))
    assert [g.nodes for g in merged] == [("x",), ("y", "z")]
    both = (fix("merge", ("y", "z")), fix("merge", ("x", "y")))
    assert [g.nodes for g in p.group(photos, p.joined(PROFILE, links, both))] == [("x", "y", "z")]


def test_the_corrections_example_applies_to_the_components_example() -> None:
    asked = load("examples/provisional-corrections.example.json")
    jsonschema.validate(asked, load("provisional-corrections.schema.json"))
    fixes = p.parse_corrections(asked, "2026-12-14T17:00:00Z")
    assert [f.reason for f in fixes][1] == "conferido nas folhas de contato"
    previous = json.loads(EXAMPLE.read_text("utf-8"))
    made = p.corrected_document(
        previous, "c" * 64, fixes, {"components_id": "v3", "created_at": "x"}
    )
    assert made["previous"] == {"components_id": previous["components_id"], "sha256": "c" * 64}
    assert [c["nodes"] for c in made["components"]] == [
        ["f-001", "f-002"],
        ["f-003", "f-004", "f-005", "f-006"],
    ]
    with pytest.raises(p.ComponentsError, match="campos"):
        p.parse_corrections({**asked, "extra": 1}, "x")
