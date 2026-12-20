"""The lot result by component (EPIC-057 Lote 1, ADR-067 D1 a D4).

A lot of seven photos: strip c001 (a seed, a photo the graph recovered, one all its neighbours
refused), strip c002 (a reviewable photo the Owner approved, a reviewable one with no seed
neighbour) and two photos in no component (an image missing since it was registered, one the
run cancelled). No geo stack: the photos are what georef-results, the graph and the
provisional components would say."""

import copy
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.result_reporting.domain import lot as lr

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/result_reporting/geo/resultados-do-lote"
HEAD = {"lot_id": "lote-exemplo", "created_at": "2026-12-16T12:00:00+00:00"}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


SOURCES = {
    "image_results": {"sha256": sha("results.json")},
    "graph": {"graph_id": "grafo-exemplo", "sha256": sha("reference-graph.json")},
    "components": {"sha256": sha("provisional-components.json")},
}


def photo(name: str, direct: str, **kw: Any) -> lr.Photo:
    return lr.Photo(name, f"{name}.tif", f"fotos/{name}.tif", f"{name}-positivo", direct, **kw)


PHOTOS = [
    photo("a1", "accepted", graph="seed", component="c001", graph_component="g001",
          product="orthophoto"),
    photo("a2", "rejected", code="verification.insufficient_evidence", graph="dependent",
          via="a1-positivo", component="c001", graph_component="g001", product="orthophoto"),
    photo("a3", "rejected", code="verification.insufficient_evidence", graph="unresolved",
          graph_reason="all_neighbours_refused", component="c001", graph_component="g003"),
    photo("b1", "reviewable", graph="seed", approved=True, component="c002",
          graph_component="g004", product="homography"),
    photo("b2", "reviewable", graph="unresolved", graph_reason="no_seed_neighbour",
          component="c002", graph_component="g005"),
    photo("x1", "failed", code="input.unavailable"),
    photo("y1", "cancelled"),
]  # fmt: skip


@pytest.fixture
def document() -> dict[str, Any]:
    return lr.build(HEAD, PHOTOS, SOURCES)


def test_components_and_the_lot_say_what_their_photos_give(document: dict[str, Any]) -> None:
    """D2, D3: usable by origin; each component and the lot by how many of their photos are
    usable; the lot is partially_succeeded, in the job's words."""
    assert document["status"] == "partially_succeeded"
    states = {c["component_id"]: (c["status"], c["usable"], c["unusable"])
              for c in document["components"]}  # fmt: skip
    assert states == {
        "c001": ("partial", 2, 1),
        "c002": ("partial", 1, 1),
        "solo:x1": ("unresolved", 0, 1),
        "solo:y1": ("unresolved", 0, 1),
    }
    rows = {r["image_id"]: r for r in document["photos"]}
    assert [rows[i]["origin"] for i in ("a1", "a2", "b1")] == ["direct", "graph", "approved"]
    assert rows["a3"]["reason"] == "all_neighbours_refused"
    assert rows["x1"]["reason"] == "failed:input.unavailable"
    assert document["summary"] == {
        "photos": 7,
        "usable": 3,
        "unusable": 4,
        "by_origin": {"direct": 1, "approved": 1, "graph": 1},
        "by_product": {"orthophoto": 2, "homography": 1, "not_rendered": 0},
        "components": {"resolved": 0, "partial": 2, "unresolved": 2},
        "reasons": {
            "all_neighbours_refused": 1,
            "cancelled": 1,
            "failed:input.unavailable": 1,
            "no_seed_neighbour": 1,
        },
    }
    graph = {c["component_id"]: c["graph_components"] for c in document["components"]}
    assert graph["c001"] == ["g001", "g003"] and graph["solo:x1"] == []


def test_every_unusable_photo_has_a_next_step_with_its_command(document: dict[str, Any]) -> None:
    """D4: the reason leads to the catalog's actions, a reviewable photo is offered review
    first, the command names the photos, and a missing image is to be restored."""
    rows = {r["image_id"]: r for r in document["photos"]}
    assert rows["b2"]["next_steps"] == ["review_and_approve", "approve_neighbour",
                                        "alternative_source"]  # fmt: skip
    assert rows["a3"]["next_steps"] == ["mosaic", "approve_neighbour", "alternative_source"]
    assert rows["x1"]["next_steps"] == ["restore_input"] and rows["y1"]["next_steps"] == ["rerun"]
    assert all(r["next_steps"] == [] for r in rows.values() if r["usable"])
    steps = {c["component_id"]: c["next_steps"] for c in document["components"]}
    (review,) = [s for s in steps["c002"] if s["action"] == "review_and_approve"]
    assert review["photos"] == ["b2-positivo"]
    assert "--approve b2-positivo --by <QUEM>" in review["command"]
    (mosaic,) = [s for s in steps["c001"] if s["action"] == "mosaic"]
    assert "--photos a3-positivo --max-depth 2 --mosaic" in mosaic["command"]
    assert steps["solo:y1"][0]["command"].endswith("--pair y1-positivo")
    assert steps["solo:x1"][0]["command"] is None and steps["c001"][0]["description"]


def test_reasons_outside_the_catalog_and_by_prefix() -> None:
    assert lr.actions("evidence_mismatch:pose", False) == ("redo",)
    assert lr.actions("not_orthophoto:no_pose", False) == ("fit_camera",)
    assert lr.actions("sgv_rejected:verification.x", False) == ("alternative_source",)
    assert lr.actions("failed:matching.too_few", False) == ("rerun",)
    assert lr.actions("algo_novo", True) == ("review_and_approve", "inspect")


def test_the_whole_lot_or_none_of_it() -> None:
    usable = [p for p in PHOTOS if p.image_id in ("a1", "a2", "b1")]
    assert lr.build(HEAD, usable, SOURCES)["status"] == "succeeded"
    unusable = [p for p in PHOTOS if p.image_id not in ("a1", "a2", "b1")]
    found = lr.build(HEAD, unusable, SOURCES)
    assert found["status"] == "failed"
    assert {c["status"] for c in found["components"]} == {"unresolved"}


def test_a_stored_lot_result_must_be_what_its_photos_give(document: dict[str, Any]) -> None:
    """Invariants (fail-closed): states, counts and steps are recomputed on reading."""
    assert lr.parse_lot(json.loads(json.dumps(document))) == document
    for change in (
        lambda d: d.update(status="succeeded"),
        lambda d: d["components"][0].update(status="resolved"),
        lambda d: d["summary"].update(usable=4),
        lambda d: d["photos"][2].update(next_steps=["inspect"]),
        lambda d: d["photos"].append(d["photos"][0]),
        lambda d: d["photos"][0].update(origin="graph"),
        lambda d: d.update(steps_version="0.9.0"),
        lambda d: d["sources"].update(graph=None),
        lambda d: d.update(previous={"lot_id": "x", "sha256": sha("x")}),
    ):
        tampered = copy.deepcopy(document)
        change(tampered)
        with pytest.raises(lr.LotError):
            lr.parse_lot(tampered)


@pytest.mark.parametrize(
    ("kw", "problem"),
    [
        ({"graph": "seed"}, "seed não aprovada"),
        ({"graph": "seed", "approved": True, "direct": "accepted"}, "aprovada só"),
        ({"graph": "dependent"}, "via"),
        ({"graph": "unresolved"}, "motivo do grafo"),
        ({"product": "orthophoto"}, "produto"),
        ({"direct": "rejected"}, "código"),
    ],
)
def test_the_graph_and_the_image_result_must_agree(kw: dict[str, Any], problem: str) -> None:
    base = photo("z1", "reviewable")
    with pytest.raises(lr.LotError, match=problem):
        replace(base, **kw)


def test_a_retry_says_what_it_changed(document: dict[str, Any]) -> None:
    """D5: against the lot result before it, the photos recovered, the photos lost and the
    usable photos kept."""
    redone = [replace(p, graph="dependent", graph_reason=None, via="a1-positivo",
                      product="orthophoto") if p.image_id == "a3" else p
              for p in PHOTOS]  # fmt: skip
    change = lr.changes(document, redone)
    assert change == {"recovered": ["a3"], "lost": [], "kept_usable": 3}
    previous = {"lot_id": HEAD["lot_id"], "sha256": sha("lot-results.json")}
    again = lr.build({**HEAD, "lot_id": "lote-exemplo-2"}, redone, SOURCES, previous, change)
    assert lr.parse_lot(again) == again
    assert again["components"][0]["status"] == "resolved"
    with pytest.raises(lr.LotError, match="changes"):
        lr.build(HEAD, PHOTOS, SOURCES, previous, change)  # a3 is not usable here


def test_the_contract_example_is_this_lot(document: dict[str, Any]) -> None:
    """The published example is exactly what the domain builds, and the schema takes it."""
    example = json.loads((CONTRACT / "examples/lot-results.example.json").read_text("utf-8"))
    assert example == document
    schema = json.loads((CONTRACT / "lot-results.schema.json").read_text("utf-8"))
    jsonschema.validate(example, schema)


def test_the_csv_gives_each_photo_its_commands_with_the_folders(document: dict[str, Any]) -> None:
    """EPIC-057 Lote 2: one row per photo; the commands of its next steps with the run's
    folders; a cell that would be a formula starts with an apostrophe."""
    import csv
    import io

    from dsgeorref.contexts.result_reporting.adapters.lot import command as lc

    places = {"<GRAFO>": "C:/lote/grafo"}
    rows = {r["image_id"]: r for r in csv.DictReader(io.StringIO(lc.export_csv(document, places)))}
    assert list(rows) == [r["image_id"] for r in document["photos"]]
    assert "--previous C:/lote/grafo --photos a3-positivo" in rows["a3"]["commands"]
    assert rows["a1"]["commands"] == "" and rows["a1"]["usable"] == "True"
    assert rows["x1"]["component_status"] == "unresolved" and rows["x1"]["commands"] == ""
    tampered = copy.deepcopy(document)
    tampered["photos"][0]["name"] = "=SOMA(A1)"
    first = next(csv.DictReader(io.StringIO(lc.export_csv(tampered, {}))))
    assert first["name"] == "'=SOMA(A1)"
    assert lc.report(document, places)["components"][0]["next_steps"][0]["command"] is not None


def test_the_subset_to_try_again(document: dict[str, Any], tmp_path: Path) -> None:
    """EPIC-057 Lote 3 (D5): only photos that are not usable; components, states and
    reasons narrow (a reason also takes those starting with it and a colon); the steps of
    the subset with their commands; the graph's retry for the photos it left unresolved."""
    from dsgeorref.contexts.result_reporting.adapters.lot import retry as lt

    def ids(rows: list[dict[str, Any]]) -> list[str]:
        return [r["image_id"] for r in rows]

    assert ids(lt.select(document)) == ["a3", "b2", "x1", "y1"]
    assert ids(lt.select(document, components=["c001"])) == ["a3"]
    assert ids(lt.select(document, states=["unresolved"])) == ["x1", "y1"]
    assert ids(lt.select(document, reasons=["failed"])) == ["x1"]
    assert ids(lt.select(document, ["c001", "c002"], reasons=["no_seed_neighbour"])) == ["b2"]
    path = tmp_path / "lot-results.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    report, code = lt.retry_file(tmp_path, {"components": ["c002"], "graph": "G:/grafo"})
    assert code == 0 and report["selected"] == 1
    assert report["graph_retry"].endswith(
        "--previous G:/grafo --photos b2-positivo --out <NOVO_GRAFO>"
    )
    assert [s["action"] for s in report["steps"]] == [
        "review_and_approve", "approve_neighbour", "alternative_source"
    ]  # fmt: skip
    assert report["plan_variants"] == []  # b2: a graph reason, no taxonomy code
    assert lt.retry_file(tmp_path, {"reasons": ["budget_exhausted"]})[1] == 3
    path.write_text(json.dumps({**document, "status": "succeeded"}), encoding="utf-8")
    assert lt.retry_file(path, {})[1] == 1


def test_the_ast10_lot_script_calls_only_commands_of_the_cli() -> None:
    """EPIC-057 Lote 4a: every `ops` command the AST-10 script runs is in the CLI contract,
    and the subset retry keeps the earlier graph's profile (two hops and the mosaic)."""
    import re

    script = (ROOT / "infra/benchmarks/corpora/ast10-mi1991/epic-057-lote.ps1").read_text("utf-8")
    cli = ROOT / "contracts/contexts/operator_experience/cli"
    contract = json.loads(next(cli.glob("*/cli.json")).read_text("utf-8"))
    called = set(re.findall(r'Ops "([a-z-]+)"', script))
    assert called == {"georef-provenance", "georef-results", "lot-results", "lot-retry",
                      "reference-graph", "reference-graph-check"}  # fmt: skip
    assert all(f"ops {c}" in contract["local_commands"] for c in called)
    assert '"--photos") + $Fotos + @("--max-depth", "2", "--mosaic"' in script


def test_the_ast10_lot_benchmark_follows_from_its_lot_results() -> None:
    """EPIC-057 Lote 4b (ADR-067 D8; Owner's run, 16/12/2026): each recorded lot result reads
    back (states, counts and steps recomputed); the provisional components are the 0.2.0
    ones the 054 evaluation measured; the graph was tried again for exactly the photos it
    left unresolved and its check came back clean; the second lot result names the first by
    its SHA-256, its changes are what the photos give, and every usable photo is kept as it
    was (REQ-BAT-001)."""
    from types import SimpleNamespace

    path = ROOT / "infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-057-lote.json"
    benchmark = json.loads(path.read_text(encoding="utf-8"))
    assert (ROOT / benchmark["commands"]).is_file()
    expected = {
        "development": {"componente-ast10-03702": "partial", "componente-ast10-8448": "resolved"},
        "validation_protected": {
            "componente-ast10-11789": "partial",
            "componente-ast10-11791": "unresolved",
            "componente-ast10-11792": "resolved",
            "componente-ast10-11797": "unresolved",
        },
    }
    for name, found in benchmark["splits"].items():
        first, second = found["lot_1"]["document"], found["lot_2"]["document"]
        assert lr.parse_lot(first) == first and lr.parse_lot(second) == second, name
        states = {c["component_id"]: c["status"] for c in first["components"]}
        assert states == expected[name] and first["status"] == "partially_succeeded"
        sizes = sorted((len(c["photos"]) for c in first["components"]), reverse=True)
        assert sizes == found["components"]["evaluation"]["sizes"], name
        unresolved = [r["attempt"] for r in first["photos"] if r["graph_status"] == "unresolved"]
        assert found["graph_retry"]["photos"] == unresolved, name
        assert found["graph_retry"]["check"] == {"ok": True, "changed": {}, "invalidated": []}
        assert second["previous"] == {"lot_id": first["lot_id"], "sha256": found["lot_1"]["sha256"]}
        photos = [
            SimpleNamespace(image_id=r["image_id"], usable=r["usable"]) for r in second["photos"]
        ]
        assert second["changes"] == lr.changes(first, photos)
        kept = [r for r in first["photos"] if r["usable"]]
        assert kept == [r for r in second["photos"] if r["usable"]], name  # successes kept
        assert second["changes"]["kept_usable"] == len(kept)


def test_lot_retry_suggests_a_plan_variant_for_failures_that_ask_for_another_algorithm() -> None:
    """EPIC-065 Lote 2 (ADR-071 D5a): one PlanVariant per taxonomy code whose retryability is
    new_attempt; technical (auto_retry), hopeless (never) and graph reasons get none."""
    from dsgeorref.contexts.result_reporting.adapters.lot import retry as lt
    from dsgeorref.contexts.result_reporting.adapters.taxonomy.loading import official_taxonomy

    rows = [
        {"image_id": "p1", "reason": "sgv_rejected:verification.inaccurate_fit"},
        {"image_id": "p2", "reason": "failed:matching.too_few_correspondences"},
        {"image_id": "p3", "reason": "sgv_rejected:verification.inaccurate_fit"},
        {"image_id": "p4", "reason": "failed:execution.handler_crashed"},
        {"image_id": "p5", "reason": "failed:input.unavailable"},
        {"image_id": "p6", "reason": "budget_exhausted"},
        {"image_id": "p7", "reason": "no_candidate:verification.inaccurate_fit"},
        {"image_id": "p8", "reason": "sgv_rejected:insufficient_evidence"},  # the SGV's code
        {"image_id": "p9", "reason": "failed:insufficient_evidence"},  # not a taxonomy code
    ]
    found = lt.variants(rows, official_taxonomy())
    assert [(v["reason"], v["photos"]) for v in found] == [
        ("verification.inaccurate_fit", ["p1", "p3"]),
        ("matching.too_few_correspondences", ["p2"]),
        ("verification.insufficient_evidence", ["p8"]),
    ]
    assert found[0]["command"] == (
        "ops plan-variant <PLANO> --catalog <CATALOGO> --reason verification.inaccurate_fit "
        "--out <NOVO_PLANO> --set <TIPO>=<SHA256> --image p1 --image p3"
    )
