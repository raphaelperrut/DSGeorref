"""`dsgeorref ops relative-mosaic-locate GROUPS --verdict FILE --searches DIR --profile FILE
--out FILE [--candidate GROUP=MI ...]` (EPIC-101, ADR-075): where a lot falls, crossing the
searches of its groups.

Called again after each search. While something is missing, it says which search comes next
(`next`: the group, and the triage it is searched around, or none for the whole of Brazil;
`turn`, when the lead says how the group lies, and then the search only confirms it) and where
that search must write; the lot script (`lote-nacional.ps1`) only does what it says,
so the rules stay here (domain/locating.py). A search is a folder of --searches:
`GROUP-brasil` or `GROUP-perto-de-LEAD`, with the `triagem.json` of `ops reference-triage`,
bound to the group by the SHA-256 of its raster.

Only groups the verifier made `anchorable` are searched. When every component is settled, or
has nothing left to try, writes `lot-location` 1.0.0: the position of each photo of the
groups that agree, the area with its margin, and what became of each group; and beside it a
GeoJSON of the same, for the operator to see on a map. Exit 0 every photo placed; 3 a search
is missing, or some photos have no position; 1 unusable input.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..domain.locating import (
    Hypothesis,
    Search,
    agreed,
    area,
    disagreement,
    following,
    half_turn,
    placed,
    turn_between,
    turned,
)
from ..domain.placing import clear
from ..domain.placing import placed as centres
from ..domain.profile import MosaicError
from ..domain.straightening import beside as falls_beside
from ..domain.straightening import held_by_parts
from ..domain.verifying import check_step
from .building import sha256_of, write_json
from .reading import read_document

LOCATE_PROFILE_VERSION = "1.0.0"
LOCATION_VERSION = "1.0.0"
NUMBERS = {
    "tolerance_m": (100.0, 20_000.0),
    "margin_km": (0.0, 200.0),
    "max_leads": (1, 20),
    "candidates": (1, 50),
    "ring_sheets": (1, 20),
    "min_lead": (1.0, 100.0),
}
BESIDE_INLIERS = 10  # of the best sheet of a part that falls beside the rest of the lot
BENT = 3  # times tolerance_m: how far a whole mosaic that bent may be from its groups
OK, SOME, UNUSABLE = 0, 3, 1
BRAZIL, AROUND = "-brasil", "-perto-de-"


@dataclass(frozen=True)
class Lot:
    document: dict[str, Any]
    sha256: str
    mosaics: dict[str, Any]  # the anchorable groups, the ones that cover most ground first
    states: dict[str, str]
    profile: dict[str, float]
    folder: Path
    chosen: dict[str, str]  # group -> MI, by the operator


def _profile(path: Path) -> dict[str, float]:
    document = json.loads(path.read_text(encoding="utf-8"))
    keys = {"schema_version", "profile_id", *NUMBERS}
    if not keys <= set(document) or set(document) - keys - {"provisional", "note"}:
        raise MosaicError(f"perfil da localização: chaves {', '.join(sorted(keys))}")
    if document["schema_version"] != LOCATE_PROFILE_VERSION:
        raise MosaicError(f"perfil da localização: versão {LOCATE_PROFILE_VERSION}")
    for name, (low, high) in NUMBERS.items():
        value = document[name]
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise MosaicError(f"perfil da localização: {name} é um número")
        if not low <= value <= high:
            raise MosaicError(f"perfil da localização: {name} entre {low} e {high}")
    return {name: document[name] for name in NUMBERS}


def _lot(path: Path, options: Mapping[str, Any]) -> Lot:
    document, file = read_document(path)
    verdict = json.loads(Path(options["verdict"]).read_text(encoding="utf-8"))
    sha = sha256_of(file)
    if verdict["mosaic_sha256"] != sha:
        raise MosaicError("o veredito é de outro mosaico: rode relative-mosaic-verify de novo")
    ground = {m["id"]: m["area_km2"] or 0.0 for m in verdict["mosaics"]}
    states = {m["id"]: m["state"] for m in verdict["mosaics"]}
    ready = [m for m in document["mosaics"] if states[m["id"]] == "anchorable"]
    mosaics = {m["id"]: m for m in sorted(ready, key=lambda m: (-ground[m["id"]], m["id"]))}
    chosen = {}
    for pair in options.get("candidate") or ():
        group, _, mi = str(pair).partition("=")
        if group not in mosaics or not mi:
            raise MosaicError(f"--candidate espera GRUPO=MI, com um grupo buscado: {pair}")
        chosen[group] = mi
    return Lot(
        document, sha, mosaics, states, _profile(Path(options["profile"])),
        Path(options["searches"]), chosen,
    )  # fmt: skip


def _found(lot: Lot, group: str, triage: Mapping[str, Any]) -> tuple[Hypothesis, ...]:
    """The best sheets of a search, with where each puts the photos of the group."""
    mosaic = lot.mosaics[group]
    if triage["mosaic"]["sha256"] != mosaic["raster_sha256"]:
        raise MosaicError(f"a busca de {group} é de outro mosaico: apague a pasta dela")
    sizes = {p["name"]: (int(p["width"]), int(p["height"])) for p in lot.document["photos"]}
    canvas = int(mosaic["width"]), int(mosaic["height"])
    level = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    lies = {n: turn_between(sizes[n], level, m) for n, m in mosaic["to_mosaic"].items()}
    wanted = lot.chosen.get(group)
    kept = [c for c in triage["candidates"] if wanted in (None, c["mi"])]
    return tuple(
        Hypothesis(group, c["mi"], int(c["inliers"]),
                   centres(c["footprint"], canvas, mosaic["to_mosaic"], sizes),
                   tuple((float(x), float(y)) for x, y in c["footprint"]),
                   float(c["rotation_deg"]),
                   {n: half_turn(float(c["rotation_deg"]) + t) for n, t in lies.items()})
        for c in kept[: int(lot.profile["candidates"])]
    )  # fmt: skip


def _searches(lot: Lot) -> tuple[list[Search], dict[tuple[str, str | None], Any]]:
    """The searches done, the national ones first, in the order the groups lead."""
    done: dict[tuple[str, str | None], Any] = {}
    places: list[tuple[str, str | None]] = [(g, None) for g in lot.mosaics]
    places += [(g, lead) for lead in lot.mosaics for g in lot.mosaics if g != lead]
    for group, lead in places:
        file = lot.folder / _name(group, lead) / "triagem.json"
        if not file.is_file():
            continue
        triage = json.loads(file.read_text(encoding="utf-8"))
        if triage["complete"]:  # one the budget stopped goes on when it is asked for again
            done[(group, lead)] = triage
    return [Search(g, lead, _found(lot, g, t)) for (g, lead), t in done.items()], done


def _name(group: str, lead: str | None) -> str:
    return f"{group}{BRAZIL}" if lead is None else f"{group}{AROUND}{lead}"


def _led(lot: Lot, lead: str, done: Mapping[tuple[str, str | None], Any]) -> Path:
    """The search of a lead the others go around: the one of Brazil, or else its first."""
    near = next(n for g, n in done if g == lead)
    return lot.folder / _name(lead, near)


def _turn(lot: Lot, group: str, lead: str, searches: Sequence[Search]) -> float | None:
    """How the group lies on the ground if the lead is right: the turn of the lead's best
    sheet, and the one between the two mosaics by a photo both hold."""
    best = next((s.found[0] for s in searches if s.group == lead and s.found), None)
    here, there = (lot.mosaics[g]["to_mosaic"] for g in (group, lead))
    both = sorted(set(here) & set(there))
    if best is None or not both:
        return None
    photo = next(p for p in lot.document["photos"] if p["name"] == both[0])
    between = turn_between((photo["width"], photo["height"]), here[both[0]], there[both[0]])
    return half_turn(best.turn_deg + between)


def _todo(
    lot: Lot, step: tuple[str, str | None], searches: Sequence[Search], done: Mapping[Any, Any]
) -> dict[str, Any]:
    group, lead = step
    turn = None if lead is None else _turn(lot, group, lead, searches)
    wide = turn is None
    return {
        "group": group,
        "near": None if lead is None else str(_led(lot, lead, done)),
        "out": str(lot.folder / _name(group, lead)),
        "turn": turn,
        "near_top": int(lot.profile["candidates"]) if wide else 1,
        "near_ring": int(lot.profile["ring_sheets"]) if wide else 1,
    }


def _alone(
    lot: Lot,
    group: str,
    searches: Sequence[Search],
    done: Mapping[Any, Any],
    anchored: Sequence[Hypothesis] = (),
) -> tuple[list[Hypothesis], str | None]:
    """A component of a single group: its own sheet must stand out, fall right beside what is
    already anchored (a photo is some 15 km wide), or be the operator's."""
    there = placed(anchored).values()
    reach = 2 * 1000 * float(lot.profile["margin_km"])
    why: str | None = "a triagem não achou nenhuma folha"
    for search in searches:
        if group not in lot.chosen:
            candidates = done[(group, search.near)]["candidates"]
            why = clear(candidates, float(lot.profile["min_lead"]))
            first = search.found[0] if search.found else None
            near = first is not None and first.inliers >= BESIDE_INLIERS
            if why is not None and not (near and first and falls_beside(first, there, reach)):
                continue
        if search.found:
            return list(search.found[:1]), None
    return [], why


def _component(
    lot: Lot,
    groups: Sequence[str],
    searches: Sequence[Search],
    done: Mapping[Any, Any],
    beside: str | None,
    anchored: Sequence[Hypothesis],
) -> tuple[list[Hypothesis], tuple[str, str | None] | None, str | None]:
    """The groups that settle a component, the search it still needs, or why it stays open."""
    mine = [s for s in searches if s.group in groups and s.near in (None, beside, *groups)]
    if len(groups) == 1:
        found, why = _alone(lot, groups[0], mine, done, anchored)
    else:
        whole = next((g for g in groups if lot.mosaics[g]["component"] == g), None)
        parts = [g for g in groups if g != whole]
        every = [h for s in mine for h in s.found]
        near = float(lot.profile["tolerance_m"])
        found = held_by_parts(every, whole, agreed(every, parts, whole, near), BENT * near)
        if not found and whole is not None:
            found, _ = _alone(lot, whole, [s for s in mine if s.group == whole], done)
        why = None if found else "os grupos não concordam entre si"
    leads = int(lot.profile["max_leads"])
    return found, following(groups, mine, bool(found), leads, beside), why


def _silent(lot: Lot, searches: Sequence[Search]) -> dict[str, str]:
    """The groups whose searches found no sheet: they neither confirm nor deny."""
    spoke = {s.group for s in searches if s.found}
    return {g: "não achou nenhuma folha: nem confirma, nem desmente" for g in lot.mosaics
            if g not in spoke}  # fmt: skip


def _rows(lot: Lot, chosen: Sequence[Hypothesis], why: Mapping[str, str]) -> list[dict[str, Any]]:
    """What became of each group; an agreed one is anchored, and only an anchorable may be."""
    found = {h.group: h for h in chosen}
    rows = []
    for mosaic in lot.document["mosaics"]:
        name, state = mosaic["id"], lot.states[mosaic["id"]]
        mine = found.get(name)
        reason: str | None = None
        gaps: list[float] = []
        if mine is not None:
            check_step(state, "anchored")
            state = "anchored"
            others = (disagreement(mine, h) for h in chosen if h.group != name)
            gaps = [g for g in others if g is not None]
        elif name not in lot.mosaics:
            reason = "recusado, pequeno demais ou sem área: não entra na busca nacional"
        else:
            reason = why.get(name, "não concorda com os outros grupos")
        rows.append(
            {"group": name, "component": mosaic.get("component", name), "state": state,
             "mi": mine.mi if mine else None, "inliers": mine.inliers if mine else None,
             "worst_disagreement_m": round(max(gaps), 1) if gaps else None, "reason": reason}
        )  # fmt: skip
    return rows


def _written(
    lot: Lot, out: Path, chosen: Sequence[Hypothesis], why: Mapping[str, str]
) -> dict[str, Any]:
    where, turns = placed(chosen), turned(chosen)
    names = [p["name"] for p in lot.document["photos"]]
    feet = [h.footprint for h in chosen]
    ground = area(feet, float(lot.profile["margin_km"])) if feet else None
    document = {
        "schema_version": LOCATION_VERSION,
        "mosaic": {"sha256": lot.sha256},
        "chosen_by": "operator" if lot.chosen else "agreement",
        "groups": _rows(lot, chosen, why),
        "sheets": sorted({h.mi for h in chosen}),
        "area": ground,
        "photos": [
            {"name": n, "longitude": round(x, 5), "latitude": round(y, 5), "turn_deg": turns[n]}
            for n, (x, y) in where.items()
        ],
        "without_position": sorted(set(names) - set(where)),
    }
    write_json(out, document)
    write_json(out.with_suffix(".geojson"), _map(document, chosen))
    return document


def _map(document: Mapping[str, Any], chosen: Sequence[Hypothesis]) -> dict[str, Any]:
    def feature(kind: str, geometry: str, at: Any, **more: Any) -> dict[str, Any]:
        return {"type": "Feature", "properties": {"tipo": kind, **more},
                "geometry": {"type": geometry, "coordinates": at}}  # fmt: skip

    features = [
        feature(
            "grupo",
            "Polygon",
            [[*h.footprint, h.footprint[0]]],
            nome=h.group,
            mi=h.mi,
            pontos=h.inliers,
        )
        for h in chosen
    ]
    features += [
        feature("foto", "Point", [p["longitude"], p["latitude"]], nome=p["name"])
        for p in document["photos"]
    ]
    if document["area"]:
        west, south, east, north = document["area"]["bounds"]
        ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
        features.insert(0, feature("area", "Polygon", [ring], nome="área do lote com margem"))
    return {"type": "FeatureCollection", "features": features}


def locate_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: verdict, searches, profile, out, candidate."""
    try:
        lot = _lot(path, options)
        searches, done = _searches(lot)
        parts: dict[str, list[str]] = {}
        for name, mosaic in lot.mosaics.items():
            parts.setdefault(str(mosaic.get("component", name)), []).append(name)
        chosen: list[Hypothesis] = []
        why: dict[str, str] = {}
        beside: str | None = None
        for groups in parts.values():
            found, step, reason = _component(lot, groups, searches, done, beside, chosen)
            if step is not None:
                todo = _todo(lot, step, searches, done)
                return {"ok": False, "next": todo, "searches_done": len(searches)}, SOME
            chosen += found
            if found and beside is None:
                # the one already searched in Brazil: the other parts were searched around it
                led = {s.group for s in searches if s.near is None}
                beside = max(found, key=lambda h: (h.group in led, h.inliers)).group
            why |= {g: reason for g in groups if reason}
        out = Path(options["out"])
        document = _written(lot, out, chosen, _silent(lot, searches) | why)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "next": None, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    report = {
        "ok": bool(document["photos"]) and not document["without_position"],
        "next": None,
        "written": str(out),
        **{k: document[k] for k in ("sheets", "area", "groups", "without_position")},
        "photos": len(document["photos"]),
    }
    return report, OK if report["ok"] else SOME
