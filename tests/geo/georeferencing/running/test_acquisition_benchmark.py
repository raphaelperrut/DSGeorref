"""EPIC-060 Lote 3 (ADR-069 D9, REQ-SRC-005): the acquisition policy on the AST-10.

The Owner's round of 20/12/2026 (`epic-059-busca.ps1`, CLI 1.83.0, policy `aquisicao-0.1.0` in
`preview_consent`) is the live part: he consented to the TM downloads when asked, the SPOT and
the MSS mosaic came from his folders, and the ledgers of each plan and each preparation went
from searched to used. The benchmark keeps each round's request and search, the consent and
the two ledgers; this test checks them again and replays each plan:

- in `preview_consent`, with the live answer: the same preview SHA-256 and the same consent;
- in `none` and `automatic`: the decisions recorded in the benchmark;
- negatives: paid and ambiguous scenes put among the chosen ones are blocked in every mode,
  and the live consent does not hold for the changed preview.
"""

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import reference_plan as rp
from dsgeorref_geo.contexts.reference_discovery.domain import acquisition as aq
from dsgeorref_geo.contexts.reference_discovery.domain.search.fields import digest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CORPUS = ROOT / "infra/benchmarks/corpora/ast10-mi1991"
BENCHMARK = CORPUS / "benchmark-epic-060-aquisicao.json"
POLICY = ROOT / "infra/discovery-profiles/aquisicao-0.1.0.json"
PROFILE = ROOT / "infra/discovery-profiles/busca-espacotemporal-0.4.0.json"
RECIPES = ROOT / "infra/discovery-profiles/receitas-de-referencia-0.3.0.json"
CATALOGUES = ROOT / "infra/sources/busca-de-cenas/catalogos-de-cenas.json"
NEGATIVES = ("paid_blocked", "unknown_cost_blocked", "unclassified_blocked",
             "rights_unrecorded_blocked")  # fmt: skip


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, document: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def with_negatives(search: dict[str, Any]) -> dict[str, Any]:
    """The search with one chosen scene copied as a paid or ambiguous catalogue offer, per
    state."""
    document = copy.deepcopy(search)
    by_id = {s["scene_id"]: s for s in document["scenes"]}
    model = by_id[document["chosen"][0]]
    name = re.split(r"[\\/]", str(model["url"]))[-1]
    for state in NEGATIVES:  # offered by a catalogue: a file already here is no acquisition (D7)
        url = f"https://catalogo.invalid/{state}/{name}"
        scene = dict(model, scene_id=f"NEGATIVA-{state}", availability=state, url=url)
        document["scenes"].append(scene)
        document["chosen"].append(scene["scene_id"])
    return document


def replay(folder: Path, request: Any, search: Any, mode: str, answer: str) -> dict[str, Any]:
    """`reference-plan` again, on the recorded request and search, with the policy in `mode`
    and the operator's `answer` when asked (by raphaelperrut)."""
    policy = _write(folder / "politica.json", _load(POLICY) | {"mode": mode})
    _write(folder / "busca" / "reference-search.json", search)
    options = {"request": str(_write(folder / "pedido.json", request)),
               "recipes": str(RECIPES), "catalogues": str(CATALOGUES), "profile": str(PROFILE),
               "out": str(folder / "plano"), "scenes": None, "speed_mb_s": 0.4,
               "acquisition_policy": str(policy), "by": "raphaelperrut"}  # fmt: skip
    answers = iter([answer, ""])
    report, _ = rp.plan_file(folder / "busca", options, lambda *_: next(answers))
    consent = folder / "plano" / "consentimento.json"
    return {
        "decision": report["decision"],
        "actions": {r["scene_id"]: r["acquisition"]["action"] for r in report["scenes_needed"]},
        "states": report["acquisition"]["states"],
        "preview_sha256": report["acquisition"]["preview_sha256"],
        "consent": _load(consent) if consent.is_file() else None,
    }


def _rounds() -> list[dict[str, Any]]:
    return list(_load(BENCHMARK)["rounds"])


def _search(entry: dict[str, Any]) -> Any:
    path = CORPUS / entry["search"]["file"]
    search = _load(path)
    assert digest(search) == entry["search"]["sha256"]
    return search


@pytest.mark.parametrize("entry", _rounds(), ids=lambda e: f"{e['partition']}-{e['round']}")
def test_the_live_round_follows_from_its_plan(tmp_path: Path, entry: dict[str, Any]) -> None:
    live, search = entry["live"], _search(entry)
    answer = "1" if live["consent"] else "2"
    again = replay(tmp_path, entry["request"], search, "preview_consent", answer)
    assert again["preview_sha256"] == live["preview_sha256"]
    assert again["decision"] == live["decision"] and again["actions"] == live["actions"]
    assert again["states"] == aq.check_ledger(live["plan_ledger"])
    policy_sha = digest(_load(POLICY))
    assert live["plan_ledger"]["policy_sha256"] == policy_sha
    if live["consent"]:
        needs = [s for s, a in live["actions"].items() if a == "needs_consent"]
        aq.check_consent(live["consent"], live["preview_sha256"], policy_sha, needs)
        assert again["consent"]["scenes"] == live["consent"]["scenes"]
    if live["prepare_ledger"] is not None:  # append-only: the plan's entries, then more
        entries = live["prepare_ledger"]["entries"]
        assert entries[: len(live["plan_ledger"]["entries"])] == live["plan_ledger"]["entries"]
        assert aq.check_ledger(live["prepare_ledger"]) == live["prepare_states"]


@pytest.mark.parametrize("entry", _rounds(), ids=lambda e: f"{e['partition']}-{e['round']}")
@pytest.mark.parametrize("mode", ["none", "automatic"])
def test_the_other_modes_on_the_same_round(
    tmp_path: Path, entry: dict[str, Any], mode: str
) -> None:
    again = replay(tmp_path, entry["request"], _search(entry), mode, "2")
    recorded = entry["replay"][mode]
    assert {k: again[k] for k in ("decision", "actions", "states")} == recorded
    assert again["consent"] is None  # neither mode asks: none never, automatic within limits


@pytest.mark.parametrize("entry", [e for e in _rounds() if e["negatives"]],
                         ids=lambda e: f"{e['partition']}-{e['round']}")  # fmt: skip
@pytest.mark.parametrize("mode", list(aq.MODES))
def test_free_acquisition_policy_on_the_ast10_fails_closed_paid_ambiguous(
    tmp_path: Path, entry: dict[str, Any], mode: str
) -> None:
    """D5: paid or ambiguous scenes are blocked in every mode, also answering 1; and the live
    consent does not hold for the preview they changed (D3)."""
    again = replay(tmp_path, entry["request"], with_negatives(_search(entry)), mode, "1")
    blocked = {s: a for s, a in again["actions"].items() if s.startswith("NEGATIVA-")}
    assert blocked == dict.fromkeys((f"NEGATIVA-{s}" for s in NEGATIVES), "blocked")
    assert all(again["states"][s] == "blocked" for s in blocked)
    assert again["consent"] is None or not set(blocked) & set(again["consent"]["scenes"])
    assert entry["negatives"][mode] == again["actions"]
    live = entry["live"]
    if live["consent"]:
        needs = [s for s, a in live["actions"].items() if a == "needs_consent"]
        with pytest.raises(aq.AcquisitionError):
            aq.check_consent(live["consent"], again["preview_sha256"],
                             digest(_load(POLICY)), needs)  # fmt: skip


def test_the_summary_follows_from_the_rounds() -> None:
    benchmark = _load(BENCHMARK)
    rounds = benchmark["rounds"]
    live = [r["live"] for r in rounds]
    states = [s for r in live for s in (r["prepare_states"] or r["plan_states"]).values()]
    summary = {
        "rounds": len(rounds),
        "consents": sum(1 for r in live if r["consent"]),
        "downloaded_files": sum(r["downloaded_files"] for r in live),
        "used": states.count("used"),
        "provided_not_used": states.count("provided"),
        "consented_not_downloaded": states.count("consented"),
        "negatives_blocked": sum(len(NEGATIVES) for r in rounds if r["negatives"]) * len(aq.MODES),
    }
    assert benchmark["summary"] == summary
