"""What the screen of a new lot is told before the lot exists (EPIC-033)."""

import uuid
from pathlib import Path

import pytest
import yaml
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.lots.process import request_of
from dsgeorref.contexts.job_orchestration.application.lots.ports import Server
from dsgeorref.contexts.job_orchestration.application.lots.service import history
from dsgeorref.contexts.job_orchestration.domain.lots.estimate import Now, Times, remaining
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from dsgeorref.contexts.job_orchestration.domain.lots.stages import STAGES

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())


def _look(desk, person=None, **given):
    return desk.checks.look(person or desk.raphael, desk.project, given)


def test_each_part_of_a_new_lot_is_answered_on_its_own(desk):
    photos = desk.around.root / "fotos"
    found = _look(desk, address=str(photos), gsd_m=2.54, region="Piracanjuba")
    assert found["folder"] == {"entry": "fotos", "path": str(photos), "photos": 5, "bytes": 5,
                               "copied": 0}  # fmt: skip
    assert found["space"]["fits"] is True and desk.around.measured == (photos, 2.54, 0)
    assert found["region"]["sheets"] == ["2336"] and found["ahead"] == 0
    assert _look(desk, folder_entry="fotos")["space"] is None  # without how big a pixel is
    for wrong, problem in (
        ({"address": "D:\\fotos"}, "folder_not_found"),
        ({"folder_entry": "nada"}, "folder_not_found"),
        ({"folder_entry": "poucas"}, "few_photos"),
    ):
        found = _look(desk, gsd_m=2.54, region="Piracanjuba", **wrong)
        assert (found["folder"], found["folder_problem"], found["space"]) == (None, problem, None)
        assert found["region"]["label"] == "Piracanjuba, GO"  # the rest is still answered
    desk.create()
    assert _look(desk) == {
        "folder": None, "folder_problem": None, "space": None, "region": None, "ahead": 1,
    }  # fmt: skip
    with pytest.raises(Denied):
        _look(desk, desk.ana, folder_entry="fotos")
    with pytest.raises(LotError, match="invalid_input"):
        _look(desk, region="x" * 121)


def test_the_region_goes_with_the_lot_to_the_script_and_an_unknown_one_is_refused(desk):
    lot = desk.create(region="Piracanjuba", proceed=True)
    assert (lot["region"], lot["region_sheets"], lot["proceed"]) == (
        "Piracanjuba, GO",
        ["2336"],
        True,
    )
    paths = dict.fromkeys(
        ("mosaic", "analysis", "sparse_model", "semidense_model", "terrain", "output"), "x"
    )
    asked = request_of({**lot, "output_path": "s"}, Server(paths, desk.around.root, True))
    assert asked["Regiao"] == ["2336"] and asked["SeguirMesmoAssim"] is True
    with pytest.raises(LotError, match="region_unknown") as refused:
        desk.create(name="Lote 2", region="Santa Luzia")
    assert (refused.value.public, refused.value.detail) == ("lot_refused", "region_unknown")
    plain = desk.create(name="Lote 2")
    assert plain["region"] is None and plain["region_sheets"] == [] and plain["proceed"] is False


def test_a_search_around_a_region_is_not_timed_by_one_of_the_whole_country():
    def lot(sheets, seconds):
        begun, ended = "2026-12-26T00:00:00+00:00", f"2026-12-26T{seconds // 3600:02}:00:00+00:00"
        stages = [
            {"stage": s, "startedAt": begun, "finishedAt": ended} for s in ("mosaic", "search")
        ]
        return {"photos": 10, "region_sheets": sheets, "stages": stages}

    done = [lot([], 36000), lot(["2336"], 3600)]
    assert [x[1] for x in history(done)] == [{"mosaic": 36000, "search": 36000}, {"mosaic": 3600}]
    assert [x[1] for x in history(done, near=True)][1] == {"mosaic": 3600, "search": 3600}
    start = Times(dict.fromkeys(STAGES, 100.0), {}).around_a_region()
    assert remaining(1, Now(None, 0.0), [], start)["seconds"] == 510


def test_guided_ai_plan_no_raw_seven_mode_confusion():
    """REQ-AI-011: a person says what the photos are, and never which technique to use; what the
    system chose, and why, is what the screen shows."""
    schemas = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text("utf-8"))[
        "components"
    ]["schemas"]
    asked = schemas["PostProjectsProjectidLotsRequest"]["properties"]
    assert set(asked) == {
        "name", "folderEntryId", "gsdMeters", "decade", "photoType", "region",
        "proceedWithoutSpace",
    }  # fmt: skip
    told = schemas["LotCheck"]["properties"]
    assert {"folder", "folderProblem", "space", "region", "ahead"} == set(told)
    # the matchers, the card and the thresholds are the scripts' and the server's own
    paths = dict.fromkeys(
        ("mosaic", "analysis", "sparse_model", "semidense_model", "terrain", "output"), "x"
    )
    lot = {"id": uuid.uuid4(), "photos_path": "f", "gsd_m": 2.54, "decade": 1960, "proceed": False,
           "photo_type": "ast10", "output_path": "s", "region_sheets": []}  # fmt: skip
    given = request_of(lot, Server(paths, ROOT, True))
    assert given["Cuda"] is True and {"Pack", "PackLoftr"} <= set(given)
