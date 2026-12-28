"""The faster address of the same files (EPIC-101, ADR-075 D15)."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search import downloading
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.addresses import Paused, Refused
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src
from jsonschema import Draft202012Validator

ROOT = Path(__file__).parents[4]
SOURCES = ROOT / "infra/sources"
FILE = "2020_05/CENA/214_138_0/4_BC_UTM_WGS84/X_BAND0.tif"
FIRST = f"https://data.inpe.br/bdc/data/CB4A-WPM-L4-DN/{FILE}"
TWIN = f"https://www.dgi.inpe.br/api/download/TIFF/CBERS4A/{FILE}?email=pessoa%40exemplo.org"
SCENE = {"scene_id": "X", "source_id": "cbers4a-wpm-pan", "url": FIRST, "size_bytes": 5}


def _config() -> dict[str, Any]:
    found: dict[str, Any] = json.loads((SOURCES / "inpe-bdc/stac-provider.json").read_text("utf-8"))
    return found


@pytest.mark.parametrize(("email", "refused", "asked"), [
    ("pessoa@exemplo.org", False, [TWIN]),
    ("pessoa@exemplo.org", True, [TWIN, FIRST]),
    ("sem-arroba", False, [FIRST]),
    (None, False, [FIRST]),
])  # fmt: skip
def test_the_twin_comes_first_when_there_is_an_email(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    email: str | None, refused: bool, asked: list[str],
) -> None:  # fmt: skip
    if email is None:
        monkeypatch.delenv("DSGEOREF_INPE_EMAIL", raising=False)
    else:
        monkeypatch.setenv("DSGEOREF_INPE_EMAIL", email)
    profile = json.loads(
        (ROOT / "infra/discovery-profiles/referencia-cbers-0.1.0.json").read_text("utf-8")
    )
    scenes = SOURCES / "busca-de-cenas"
    policy = scenes / "egress-policy-cenas-inteiras.json"
    catalogues = scenes / "catalogos-de-cenas.json"
    here = downloading.SceneDownloads(catalogues, profile, policy, tmp_path, {})
    urls: list[str] = []

    def download(offer: src.Offer, pace: Any = None) -> Any:
        assert (pace is not None and pace.single and pace.same_as == FIRST) == ("dgi" in offer.url)
        assert here.gateway.availability(offer).downloadable
        urls.append(offer.url)
        if refused and "dgi" in offer.url:
            raise Refused("http_error", "status 403")
        (tmp_path / "veio").write_bytes(b"12345")
        return type("Got", (), {"path": tmp_path / "veio", "size": 5, "sha256": "0" * 64})

    monkeypatch.setattr(here.gateway, "download", download)
    here.fetch(SCENE, ["X_BAND0.tif"])
    assert urls == asked and (tmp_path / "X_BAND0.tif").is_file()
    assert "pessoa" not in capsys.readouterr().err


def test_the_configuration_follows_its_contract() -> None:
    schema = json.loads(next((ROOT / "contracts").rglob("stac-provider.schema.json")).read_text())
    validator = Draft202012Validator(schema)
    assert validator.is_valid(_config())
    for change in ({"to": "https://www.dgi.inpe.br"}, {"from": "http://data.inpe.br/"},
                   {"email_env": "com espaço"}):  # fmt: skip
        wrong = copy.deepcopy(_config())
        wrong["download_twin"] |= change
        with pytest.raises(src.SourceError):
            src.parse_stac_config(wrong)
    for change in ({"api_root": "http://www.dgi.inpe.br/lgi-stac"}, {"collection": "a b"}):
        wrong = copy.deepcopy(_config())
        wrong["cloud_catalogue"] |= change
        with pytest.raises(src.SourceError):
            src.parse_stac_config(wrong)
    old = _config() | {"schema_version": "1.0.0"}
    assert not validator.is_valid(old)
    with pytest.raises(src.SourceError):
        src.parse_stac_config(old)
    del old["cloud_catalogue"]
    before = old | {"schema_version": "1.1.0"}
    assert validator.is_valid(before) and src.parse_stac_config(before).clouds is None
    del old["download_twin"]
    assert validator.is_valid(old) and src.parse_stac_config(old).twin is None


def test_the_faster_address_is_asked_again_when_the_turn_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DSGEOREF_INPE_EMAIL", "pessoa@exemplo.org")
    asked: list[str] = []

    class Gateway:
        def download(self, offer: src.Offer, pace: Any) -> str:
            asked.append(offer.url)
            if "dgi" not in offer.url:
                assert pace.for_s == downloading.TURN_S
                raise Paused("timeout", "acabou a vez")
            if len(asked) < 3:
                raise Refused("http_error", "status 403")
            return "veio"

    here = object.__new__(downloading.SceneDownloads)
    here.gateway = Gateway()  # type: ignore[assignment]
    offer = src.Offer("inpe-bdc", "c", "a", FIRST, "image/tiff", 5)
    assert here._download(offer, src.parse_stac_config(_config()).twin) == "veio"
    assert asked == [TWIN, FIRST, TWIN]
