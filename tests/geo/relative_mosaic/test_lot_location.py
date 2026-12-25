"""A large relative mosaic in groups, and where the lot falls by crossing the searches of
each (EPIC-101, ADR-075)."""

import json
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest
from dsgeorref_geo.contexts.relative_mosaic.adapters.locating_command import locate_file
from dsgeorref_geo.contexts.relative_mosaic.domain.graph import components
from dsgeorref_geo.contexts.relative_mosaic.domain.grouping import grouped
from dsgeorref_geo.contexts.relative_mosaic.domain.locating import M_LAT, M_LON
from test_mosaic_verifier import STEP, block

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts/contexts/relative_mosaic/geo/mosaico-relativo"
PROFILE = ROOT / "infra/mosaic-profiles/localizacao-0.1.0.json"
GSD = 10.0  # metres per pixel of the small mosaics below


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def test_a_large_mosaic_is_cut_into_neighbouring_groups_that_share_photos() -> None:
    names, edges = block(8, 13)
    centres = {n: (int(n[2:]) * STEP, int(n[1]) * STEP) for n in names}
    groups = grouped(names, edges, centres, 15, 20, 2)
    assert len(groups) == 7
    owned = [p for g in groups for p in g.own]
    assert sorted(owned) == sorted(names)  # every photo answers to one group, and only one
    for group in groups:
        assert 10 <= len(group.own) <= 20 and group.shared
        inside = [e for e in edges if e.a in group.photos and e.b in group.photos]
        assert len(components(group.photos, inside)) == 1  # it holds together
        assert not set(group.own) & set(group.shared)
    # the groups are tied to each other by the photos they share
    pairs = [
        (a, b)
        for a in range(7)
        for b in range(a + 1, 7)
        if set(groups[a].photos) & set(groups[b].photos)
    ]
    assert {k for pair in pairs for k in pair} == set(range(7)) and len(pairs) >= 6
    # a small mosaic is not cut
    (whole,) = grouped(names[:9], edges, {}, 15, 20, 2)
    assert whole.own == tuple(sorted(names[:9])) and whole.shared == ()


class Lab:
    """Four groups in a row, each sharing photos with the next; their true place is known."""

    TRUE = (-49.0, -17.0)  # where the top left of the lot falls

    def __init__(self, folder: Path, groups: dict[str, list[str]] | None = None) -> None:
        self.folder = folder
        self.groups = groups or {
            f"grupo-{k + 1}": [f"p{n}" for n in range(3 * k, 3 * k + 5)] for k in range(4)
        }
        photos = sorted({p for g in self.groups.values() for p in g})
        self.document = {
            "schema_version": "1.2.0",
            "photos": [{"name": n, "width": 100, "height": 100} for n in photos],
            "mosaics": [
                {
                    "id": name,
                    "component": "componente-1",
                    "raster_sha256": self.sha(name),
                    "width": 600,
                    "height": 100,
                    "to_mosaic": {p: self.move(p, group) for p in group},
                }
                for name, group in self.groups.items()
            ],
        }
        self.mosaic = folder / "mosaico-relativo.json"
        self.mosaic.write_text(json.dumps(self.document), encoding="utf-8")
        self.states = dict.fromkeys(self.groups, "anchorable")

    @staticmethod
    def sha(name: str) -> str:
        return name[-1] * 64

    @staticmethod
    def move(photo: str, group: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 100.0 * (int(photo[1:]) - int(group[0][1:]))], [0, 1, 0], [0, 0, 1]]

    def verdict(self) -> Path:
        import hashlib

        path = self.folder / "veredito.json"
        rows = [
            {"id": n, "state": s, "area_km2": 900.0 - k}
            for k, (n, s) in enumerate(self.states.items())
        ]
        sha = hashlib.sha256(self.mosaic.read_bytes()).hexdigest()
        path.write_text(json.dumps({"mosaic_sha256": sha, "mosaics": rows}), encoding="utf-8")
        return path

    def corners(self, group: str, off_km: float = 0.0) -> list[list[float]]:
        first = int(self.groups[group][0][1:])
        wide = M_LON * np.cos(np.radians(self.TRUE[1]))
        west = self.TRUE[0] + (first * 100 * GSD + off_km * 1000) / wide
        east, south = west + 600 * GSD / wide, self.TRUE[1] - 100 * GSD / M_LAT
        return [[west, self.TRUE[1]], [east, self.TRUE[1]], [east, south], [west, south]]

    def search(self, where: str, candidates: list[tuple[str, int, float]]) -> None:
        """The triage of `where` (`grupo-1-brasil`...): (MI, inliers, km off the truth)."""
        group = where.split("-brasil")[0].split("-perto")[0]
        folder = self.folder / "buscas" / where
        folder.mkdir(parents=True, exist_ok=True)
        found = [
            {
                "mi": mi,
                "inliers": n,
                "inliers_by_matcher": {"loftr": n, "disk-lightglue": n},
                "footprint": self.corners(group, off),
                "rotation_deg": -8.0,
            }
            for mi, n, off in candidates
        ]
        document = {"complete": True, "mosaic": {"sha256": self.sha(group)}, "candidates": found}
        (folder / "triagem.json").write_text(json.dumps(document), encoding="utf-8")

    def locate(self, **more: Any) -> tuple[dict[str, Any], int]:
        options = {
            "verdict": self.verdict(),
            "searches": self.folder / "buscas",
            "profile": PROFILE,
            "out": self.folder / "posicoes.json",
        }
        return locate_file(self.mosaic, options | more)


def _next(report: dict[str, Any]) -> tuple[str, str | None]:
    near = report["next"]["near"]
    return report["next"]["group"], None if near is None else Path(near).name


def test_the_groups_that_agree_place_the_lot(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    report, code = lab.locate()
    assert code == 3 and _next(report) == ("grupo-1", None)  # the first, in the whole of Brazil
    lab.search("grupo-1-brasil", [("2336", 400, 0.0), ("0001", 12, 900.0)])
    for name in ("grupo-2", "grupo-3", "grupo-4"):  # the others, only around it
        report, code = lab.locate()
        assert code == 3 and _next(report) == (name, "grupo-1-brasil")
        assert Path(report["next"]["out"]).name == f"{name}-perto-de-grupo-1"
        # it shares a photo with the next one only: the others cannot tell how they lie
        beside = name == "grupo-2"
        assert report["next"]["turn"] == (-8.0 if beside else None)
        around = (report["next"]["near_top"], report["next"]["near_ring"])
        assert around == ((1, 1) if beside else (3, 3))
        off = 40.0 if name == "grupo-4" else 0.3  # the last one falls elsewhere
        lab.search(f"{name}-perto-de-grupo-1", [("2337", 90, off)])
    report, code = lab.locate()
    assert code == 3 and report["next"] is None  # some photos have no position
    document = _json(tmp_path / "posicoes.json")
    jsonschema.validate(document, _json(CONTRACT / "lot-location.schema.json"))
    rows = {g["group"]: g for g in document["groups"]}
    assert [rows[f"grupo-{k}"]["state"] for k in (1, 2, 3, 4)] == ["anchored"] * 3 + ["anchorable"]
    assert "não concorda" in rows["grupo-4"]["reason"]
    assert 0 < rows["grupo-1"]["worst_disagreement_m"] < 400
    assert document["sheets"] == ["2336", "2337"]
    assert document["without_position"] == ["p11", "p12", "p13"]  # only the last group had them
    where = {p["name"]: p for p in document["photos"]}
    assert {p["turn_deg"] for p in document["photos"]} == {-8.0}  # the photos lie as the mosaic
    true = lab.corners("grupo-1")[0][0] + 50 * GSD / (M_LON * np.cos(np.radians(17.0)))
    assert where["p0"]["longitude"] == pytest.approx(true, abs=1e-4)
    # the area holds every photo, with the margin around
    west, south, east, north = document["area"]["bounds"]
    assert all(west < p["longitude"] < east and south < p["latitude"] < north
               for p in where.values())  # fmt: skip
    assert (lab.corners("grupo-1")[0][0] - west) * 106_000 > 9_000
    kinds = [f["properties"]["tipo"] for f in _json(tmp_path / "posicoes.geojson")["features"]]
    assert kinds.count("area") == 1 and kinds.count("grupo") == 3 and kinds.count("foto") == 11


def test_when_the_groups_do_not_agree_another_one_leads(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.search("grupo-1-brasil", [("0001", 20, 900.0)])  # a wrong place
    for name in ("grupo-2", "grupo-3", "grupo-4"):
        lab.search(f"{name}-perto-de-grupo-1", [])
    assert _next(lab.locate()[0]) == ("grupo-2", None)
    lab.search("grupo-2-brasil", [("2336", 300, 0.0)])
    # the one that led to the wrong place is asked again, now around the right one
    assert _next(lab.locate()[0]) == ("grupo-1", "grupo-2-brasil")
    lab.search("grupo-1-perto-de-grupo-2", [("2336", 200, 0.0)])
    for name in ("grupo-3", "grupo-4"):
        lab.search(f"{name}-perto-de-grupo-2", [("2337", 80, 0.0)])
    report, code = lab.locate()
    assert code == 0 and report["photos"] == 14 and report["without_position"] == []
    # nobody ever agrees: three lead, and then it gives up without a place
    (tmp_path / "perdido").mkdir()
    lost = Lab(tmp_path / "perdido")
    for k in (1, 2, 3):
        lost.search(f"grupo-{k}-brasil", [])
    report, code = lost.locate()
    assert code == 3 and report["next"] is None and report["photos"] == 0
    assert all("não concordam" in g["reason"] for g in report["groups"])


def test_a_part_that_does_not_touch_the_others_is_searched_around_them_first(
    tmp_path: Path,
) -> None:
    lab = Lab(tmp_path)
    lab.document["mosaics"][3]["component"] = "componente-2"  # the last group stands apart
    lab.mosaic.write_text(json.dumps(lab.document), encoding="utf-8")
    lab.search("grupo-1-brasil", [("2336", 400, 0.0)])
    for name in ("grupo-2", "grupo-3"):
        lab.search(f"{name}-perto-de-grupo-1", [("2337", 90, 0.0)])
    report, _ = lab.locate()
    assert _next(report) == ("grupo-4", "grupo-1-brasil")  # not the whole of Brazil again
    lab.search("grupo-4-perto-de-grupo-1", [("0001", 20, 90.0), ("2337", 15, 0.0)])
    report, code = lab.locate()  # unclear and far: hours in Brazil again are not worth it
    assert (
        code == 3 and report["next"] is None and "vezes os pontos" in report["groups"][3]["reason"]
    )
    for points, expected in ((9, 3), (12, 0), (200, 0)):  # right beside the others: enough
        lab.search("grupo-4-perto-de-grupo-1", [("2337", points, 0.0), ("0001", 8, 90.0)])
        report, code = lab.locate()
        assert code == expected
    assert report["photos"] == 14 and report["sheets"] == ["2336", "2337"]


def _with_whole(folder: Path) -> Lab:
    """The four groups and the mosaic they were cut from, whose photos lie the other way up."""
    lab = Lab(folder)
    names = [f"p{n}" for n in range(14)]
    turned = {
        p: [[-1.0, 0.0, 1400.0 - 100.0 * n], [0.0, -1.0, 100.0], [0.0, 0.0, 1.0]]
        for n, p in enumerate(names)
    }
    whole = {**lab.document["mosaics"][0], "id": "componente-1", "raster_sha256": "0" * 64,
             "width": 1400, "to_mosaic": turned}  # fmt: skip
    lab.document["mosaics"].insert(0, whole)
    lab.mosaic.write_text(json.dumps(lab.document), encoding="utf-8")
    lab.states = {"componente-1": "anchorable", **lab.states}
    return lab


def _whole_search(lab: Lab, second: int) -> None:
    """The whole mosaic found in the right sheet, upside down as its photos are."""
    wide = M_LON * np.cos(np.radians(17.0))
    west, north = Lab.TRUE
    east, south = west + 1400 * GSD / wide, north - 100 * GSD / M_LAT
    corners = [[east, south], [west, south], [west, north], [east, north]]
    rows = [
        {"mi": mi, "inliers": n, "inliers_by_matcher": {"loftr": n}, "footprint": corners,
         "rotation_deg": 172.0}
        for mi, n in (("2336", 400), ("0001", second))
    ]  # fmt: skip
    folder = lab.folder / "buscas/componente-1-brasil"
    folder.mkdir(parents=True)
    document = {"complete": True, "mosaic": {"sha256": "0" * 64}, "candidates": rows}
    (folder / "triagem.json").write_text(json.dumps(document), encoding="utf-8")


def test_the_whole_mosaic_leads_and_one_group_is_enough_to_confirm_it(tmp_path: Path) -> None:
    lab = _with_whole(tmp_path)
    assert _next(lab.locate()[0]) == ("componente-1", None)  # it covers the most ground
    _whole_search(lab, 300)  # it does not stand out alone
    for k in (1, 2, 3, 4):
        report, _ = lab.locate()
        assert _next(report) == (f"grupo-{k}", "componente-1-brasil")
        step = report["next"]  # only confirms: one sheet and the ones beside it, and its turn
        assert (step["near_top"], step["near_ring"], step["turn"]) == (1, 1, -8.0)
        lab.search(f"grupo-{k}-perto-de-componente-1", [("2336", 90, 0.2)] if k == 3 else [])
    report, code = lab.locate()
    assert code == 0 and report["photos"] == 14 and report["sheets"] == ["2336"]
    states = {g["group"]: g["state"] for g in report["groups"]}
    assert states["componente-1"] == states["grupo-3"] == "anchored"
    assert states["grupo-1"] == "anchorable"  # it said nothing


def test_a_whole_mosaic_that_stands_out_needs_no_group(tmp_path: Path) -> None:
    lab = _with_whole(tmp_path)
    _whole_search(lab, 20)
    for k in (1, 2, 3, 4):
        lab.search(f"grupo-{k}-perto-de-componente-1", [])
    report, code = lab.locate()
    assert code == 0 and report["photos"] == 14 and report["groups"][0]["state"] == "anchored"


def test_a_lot_too_small_is_not_searched_and_a_single_group_must_stand_out(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.states = dict.fromkeys(lab.groups, "verified")  # verified, but with little ground
    report, code = lab.locate()
    assert code == 3 and report["next"] is None and report["photos"] == 0
    assert all("não entra na busca nacional" in g["reason"] for g in report["groups"])
    lab.states["grupo-1"] = "anchorable"
    assert _next(lab.locate()[0]) == ("grupo-1", None)
    lab.search("grupo-1-brasil", [("2336", 50, 0.0), ("0001", 40, 900.0)])
    report, code = lab.locate()  # nobody to agree with, and it does not stand out
    assert code == 3 and "vezes os pontos" in report["groups"][0]["reason"]
    report, code = lab.locate(candidate=["grupo-1=2336"])
    assert report["photos"] == 5 and _json(tmp_path / "posicoes.json")["chosen_by"] == "operator"
    assert lab.locate(candidate=["grupo-9=1"])[1] == 1


def test_the_searches_are_bound_to_their_group(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.search("grupo-1-brasil", [("2336", 400, 0.0)])
    file = tmp_path / "buscas/grupo-1-brasil/triagem.json"
    document = _json(file)
    file.write_text(json.dumps({**document, "complete": False}), encoding="utf-8")
    assert _next(lab.locate()[0]) == ("grupo-1", None)  # unfinished: it goes on
    file.write_text(json.dumps({**document, "mosaic": {"sha256": "f" * 64}}), encoding="utf-8")
    report, code = lab.locate()
    assert code == 1 and "outro mosaico" in report["problems"][0]


def test_the_official_profile_follows_its_contract() -> None:
    schema = _json(CONTRACT / "lot-location-profile.schema.json")
    jsonschema.validate(_json(PROFILE), schema)


def test_a_strip_flown_the_other_way_turns_its_photos_around(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.document["mosaics"][0]["to_mosaic"]["p1"] = [[-1, 0, 200], [0, -1, 100], [0, 0, 1]]
    lab.mosaic.write_text(json.dumps(lab.document), encoding="utf-8")
    lab.search("grupo-1-brasil", [("2336", 400, 0.0)])
    for name in ("grupo-2", "grupo-3", "grupo-4"):
        lab.search(f"{name}-perto-de-grupo-1", [("2336", 90, 0.1)])
    assert lab.locate()[1] == 0
    turns = {p["name"]: p["turn_deg"] for p in _json(tmp_path / "posicoes.json")["photos"]}
    assert turns["p0"] == -8.0 and turns["p1"] == 172.0


def test_a_part_beside_one_settled_after_it_enters_too(tmp_path: Path) -> None:
    """ADR-075 D18: a strip 11 km from another part of the lot, itself judged only later."""
    lab = Lab(tmp_path)
    for k in (2, 3):
        lab.document["mosaics"][k]["component"] = f"componente-{k}"
    lab.mosaic.write_text(json.dumps(lab.document), encoding="utf-8")
    lab.search("grupo-1-brasil", [("2336", 400, 0.0)])
    lab.search("grupo-2-perto-de-grupo-1", [("2336", 90, 0.0)])
    unclear = ("0001", 8, 90.0)
    lab.search("grupo-3-perto-de-grupo-1", [("2338", 12, 32.0), unclear])  # far from grupo-1
    lab.search("grupo-4-perto-de-grupo-1", [("2338", 5, 16.0), unclear])
    report, code = lab.locate()
    assert code == 3 and [g["mi"] for g in report["groups"][2:]] == [None, None]
    lab.search("grupo-4-perto-de-grupo-1", [("2337", 12, 16.0), unclear])  # between the two
    report, code = lab.locate()
    assert code == 0 and [g["mi"] for g in report["groups"][2:]] == ["2338", "2337"]
