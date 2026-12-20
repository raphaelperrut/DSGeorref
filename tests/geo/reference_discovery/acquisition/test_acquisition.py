"""EPIC-060 Lote 1: the acquisition policy, decision, consent and ledger (ADR-069, REQ-SRC-005)."""

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.reference_discovery.domain import acquisition as aq
from dsgeorref_geo.contexts.reference_discovery.domain.search.fields import digest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/aquisicao"
POLICY = ROOT / "infra/discovery-profiles/aquisicao-0.1.0.json"
TM = "LT05_L2SP_221069_19900425_20200915_02_T1"
NEIGHBOUR = "LT05_L2SP_222069_19890515_20200916_02_T1"
MSS = "LM01_L1GS_237069_19730521_20250616_02_T2"
PAID = "SPOT5_HRG_2004_PAGA"
WHEN = "2026-12-20T00:30:00-03:00"
SHA = "c" * 64


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _policy(**change: Any) -> dict[str, Any]:
    return _load(POLICY) | change


def _items() -> list[aq.Item]:
    """A preview like the AST-10's: two TM to download, a Landsat 1 MSS behind the USGS
    login, a paid scene, one of unknown cost and one already in the operator's folder."""
    return [
        aq.Item(TM, "landsat-tm", "available", 120_000_000),
        aq.Item(NEIGHBOUR, "landsat-tm", "available", 114_000_000),
        aq.Item(MSS, "landsat-mss", "requires_authorization", None),
        aq.Item(PAID, "spot-xs", "paid_blocked", 300_000_000),
        aq.Item("CENA_CUSTO_DESCONHECIDO", "spot-pan", "unknown_cost_blocked", None),
        aq.Item("013-018_S1_XS", "spot-xs", "available", 27_000_000, "operator_folder"),
    ]


def _consent() -> dict[str, Any]:
    return aq.consent_document(SHA, digest(_policy()), [TM, NEIGHBOUR], "raphaelperrut", WHEN)


def _ledger() -> dict[str, Any]:
    """The life of one TM scene, the operator's SPOT and the paid one."""
    steps = [
        (TM, "landsat-tm", "searched", {"search_sha256": "a" * 64}),
        (TM, "landsat-tm", "selected", {"search_sha256": "a" * 64}),
        (TM, "landsat-tm", "previewed", {"preview_sha256": SHA}),
        (TM, "landsat-tm", "consented", {"consent_sha256": digest(_consent())}),
        (TM, "landsat-tm", "downloaded", {"sha256": "d" * 64, "availability": "available"}),
        (TM, "landsat-tm", "used", {"sha256": "d" * 64, "reference_sha256": "e" * 64}),
        ("013-018_S1_XS", "spot-xs", "searched", {"search_sha256": "a" * 64}),
        ("013-018_S1_XS", "spot-xs", "selected", {"search_sha256": "a" * 64}),
        ("013-018_S1_XS", "spot-xs", "provided", {"sha256": "f" * 64}),
        (PAID, "spot-xs", "searched", {"search_sha256": "a" * 64}),
        (PAID, "spot-xs", "blocked", {"reason": "paid_blocked"}),
    ]
    entries = [{"seq": n, "scene_id": s, "source_id": src, "state": state, "at": WHEN,
                "evidence": evidence}
               for n, (s, src, state, evidence) in enumerate(steps, start=1)]  # fmt: skip
    return {"schema_version": "1.0.0", "lot_id": "ast10-validation-protected",
            "policy_sha256": digest(_policy()), "entries": entries}  # fmt: skip


def test_the_contracts_and_their_examples() -> None:
    documents = {"acquisition-policy": _policy(), "acquisition-consent": _consent(),
                 "acquisition-ledger": _ledger()}  # fmt: skip
    for name, document in documents.items():
        jsonschema.validate(document, _load(CONTRACT / f"{name}.schema.json"))
        assert _load(CONTRACT / f"examples/{name}.example.json") == document, name
    policy = aq.parse_acquisition_policy(_policy())
    assert (policy.mode, policy.max_scenes, policy.provisional) == ("preview_consent", 20, True)


def test_free_acquisition_policy_states_fail_closed_paid_ambiguous() -> None:
    """REQ-SRC-005: searching, selecting, downloading and using are distinct states; an
    automatic acquisition needs a free, authorised scene and an explicit policy; a paid or
    ambiguous one is blocked in every mode, and no consent unlocks it (ADR-069 D2, D4, D5)."""
    actions = {}
    for mode in aq.MODES:
        outcomes = aq.decide(_items(), aq.parse_acquisition_policy(_policy(mode=mode)))
        actions[mode] = {o.scene_id: o.action for o in outcomes}
        assert actions[mode][PAID] == "blocked"
        assert actions[mode]["CENA_CUSTO_DESCONHECIDO"] == "blocked"
        assert actions[mode][MSS] == "operator" and actions[mode]["013-018_S1_XS"] == "have"
    assert actions["none"][TM] == "not_acquired"
    assert actions["preview_consent"][TM] == "needs_consent"
    assert actions["automatic"][TM] == actions["automatic"][NEIGHBOUR] == "automatic"
    one = {"max_scenes": 1, "max_bytes": None}
    narrow = aq.parse_acquisition_policy(_policy(mode="automatic", limits=one))
    assert {o.action for o in aq.decide(_items()[:2], narrow)} == {"needs_consent"}
    unknown = [aq.Item(TM, "landsat-tm", "available", None)]
    automatic = aq.parse_acquisition_policy(_policy(mode="automatic"))
    assert aq.decide(unknown, automatic)[0].action == "needs_consent"  # unknown size
    outside = aq.parse_acquisition_policy(_policy(sources=["landsat-tm"]))
    assert aq.decide([aq.Item(MSS, "landsat-mss", "available", 1)], outside)[0].action == "blocked"
    assert aq.check_ledger(_ledger()) == {TM: "used", "013-018_S1_XS": "provided",
                                          PAID: "blocked"}  # fmt: skip
    for broken in (_skip("selected"), _download_of(PAID), _without_consent(), _other_file()):
        with pytest.raises(aq.AcquisitionError):
            aq.check_ledger(broken)


def _skip(state: str) -> dict[str, Any]:
    ledger = _ledger()
    entries = [e for e in ledger["entries"] if not (e["scene_id"] == TM and e["state"] == state)]
    ledger["entries"] = [e | {"seq": n} for n, e in enumerate(entries, start=1)]
    return ledger


def _download_of(scene: str) -> dict[str, Any]:
    ledger = _ledger()
    last = ledger["entries"][-1]
    last.update(state="downloaded",
                evidence={"sha256": "9" * 64, "availability": "paid_blocked"})  # fmt: skip
    ledger["entries"][-1] = last | {"scene_id": scene}
    return ledger


def _without_consent() -> dict[str, Any]:
    return _skip("consented")  # previewed -> downloaded without automatic: true


def _other_file() -> dict[str, Any]:
    ledger = _ledger()
    ledger["entries"][5]["evidence"]["sha256"] = "1" * 64
    return ledger


def test_an_automatic_policy_may_download_a_previewed_scene_without_consent() -> None:
    ledger = _skip("consented")
    ledger["entries"][3]["evidence"]["automatic"] = True
    assert aq.check_ledger(ledger)[TM] == "used"


def test_the_consent_holds_only_for_its_preview_policy_and_scenes() -> None:
    """ADR-069 D3: a preview that changed has another SHA-256, and the consent goes with it."""
    policy_sha = digest(_policy())
    assert aq.check_consent(_consent(), SHA, policy_sha, [NEIGHBOUR, TM])["by"] == "raphaelperrut"
    wrong = (("d" * 64, policy_sha, [TM, NEIGHBOUR]), (SHA, "0" * 64, [TM, NEIGHBOUR]),
             (SHA, policy_sha, [TM]))  # fmt: skip
    for preview, policy, scenes in wrong:
        with pytest.raises(aq.AcquisitionError):
            aq.check_consent(_consent(), preview, policy, scenes)
    for change in ({"by": " "}, {"at": "2026-12-20T00:30:00"}, {"scenes": [TM, TM]},
                   {"preview_sha256": "x"}, {"extra": 1}):  # fmt: skip
        with pytest.raises(aq.AcquisitionError):
            aq.parse_consent(_consent() | change)


@pytest.mark.parametrize(
    "change",
    [
        {"mode": "buy"},
        {"sources": []},
        {"sources": ["landsat-tm", "landsat-tm"]},
        {"limits": {"max_scenes": 0, "max_bytes": None}},
        {"limits": {"max_scenes": None}},
        {"schema_version": "2.0.0"},
        {"provisional": "sim"},
    ],
)
def test_a_policy_that_cannot_be_trusted_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(aq.AcquisitionError):
        aq.parse_acquisition_policy(copy.deepcopy(_policy()) | change)
