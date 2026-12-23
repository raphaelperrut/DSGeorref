"""`dsgeorref ops reference-next` and `ops reference-cascade` (EPIC-059 Lote 6c, ADR-068 D16,
D17).

`reference-next PEDIDO --search DIR --out FILE [--manifest FILE --verdicts DIR ...]`: the request
of the cascade's next round. A round is a request, its search (`reference-search.json`) and,
when it prepared pairs, the derived manifest and the SGV's verdicts of those pairs
(`georef-verify`). The photos it did not resolve go on, each excluding every source a chosen
scene that covered it came from; a photo the SGV accepted, or one no chosen scene covered, is
dropped with the reason. Exit 0 written; 3 no photo left (nothing written); 1 unusable input.

`reference-cascade PEDIDO --round MANIFEST VERDICTS ... --out FILE`: every round's attempts by
photo (every photo of the first round's request, also one never matched) and the one that
counts (D17), as `reference-cascade` 1.0.0. A round with no pairs is given as `- -`.
Exit 0 every photo with an accepted result; 3 some without; 1 unusable.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain.scenes import cascade as cs
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import parse_scene_request
from dsgeorref_geo.contexts.reference_discovery.domain.search.fields import digest

from ...domain import corpus, sgv
from .checking import load
from .verifying import SUMMARY

OK, NOTHING, UNUSABLE = 0, 3, 1
SEARCH = "reference-search.json"
NONE = "-"


def _write(out: Path, document: Mapping[str, Any]) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _tried(search: Mapping[str, Any]) -> dict[str, set[str]]:
    """The sources of the chosen scenes that covered each photo, in part or whole."""
    sources = {s["scene_id"]: s["source_id"] for s in search["scenes"]}
    chosen = set(search["chosen"])
    return {found["photo_id"]: {sources[s] for s in found["covered_by"] if s in chosen}
            for found in search["photos"]}  # fmt: skip


def _attempts(
    manifest_path: Path, verdicts: Path, number: int
) -> tuple[dict[str, Any], dict[str, list[cs.Attempt]]]:
    """(the round's entry, its attempts by photo): the pairs the SGV judged in the round."""
    document = load(manifest_path, "manifesto")
    manifest = corpus.parse(document)
    summary = load(verdicts / SUMMARY, "verify.json")
    if summary.get("corpus_digest") != manifest.digest:
        raise corpus.CorpusError(f"rodada {number}: os vereditos são de outro manifesto")
    assets = {a["asset_id"]: a for a in document["assets"]}
    pairs = {p["pair_id"]: p for p in document["pairs"]}
    found: dict[str, list[cs.Attempt]] = {}
    for row in summary["pairs"]:
        pair = pairs.get(row["pair_id"])
        if pair is None or pair["kind"] != "positive":
            continue
        raw = load(verdicts / f"{row['pair_id']}.json", "veredito")
        verdict = sgv.parse_verdict(raw, raw.get("failure_class") != "no_candidate")
        p50 = verdict.metrics.get("transfer_error_p50_m")
        source = assets[pair["reference_asset_id"]].get("source_id", "?")
        found.setdefault(pair["target_asset_id"], []).append(
            cs.Attempt(number, source, row["pair_id"], verdict.verdict, p50)
        )
    profile = summary.get("sgv_profile")
    entry = {"round": number, "manifest_sha256": manifest.digest, "sgv_profile": profile}
    return entry, found


def attempts_of(manifest: Path, verdicts: Path, number: int) -> dict[str, list[cs.Attempt]]:
    """One run's judged attempts by photo (the neighbour check reads each of them)."""
    return _attempts(manifest, verdicts, number)[1]


def rank_of(attempt: cs.Attempt) -> int | None:
    """The rank of the SGV's verdict, the smaller the better; None when it never counts."""
    return cs.RANK.get(attempt.verdict)


def best_of(attempts: Sequence[cs.Attempt]) -> cs.Attempt | None:
    return cs.choose(attempts)  # D17


def again_file(first: Path, tried: Mapping[str, set[str]], out: Path) -> list[str]:
    """One more round for the photos of `tried` (photo to the sources it was tried with) that
    are in the first request, accepted by the SGV or not; the ones written, none: no file."""
    request = load(first, "pedido")
    parse_scene_request(request)
    if out.exists():
        raise corpus.CorpusError(f"{out.name} já existe")
    photos = [p for p in request["photos"] if p["photo_id"] in tried]
    kept = [
        {**p, "exclude_sources": sorted(set(p["exclude_sources"]) | tried[p["photo_id"]])}
        for p in photos
    ]
    if kept:
        following = {**request, "photos": kept}
        parse_scene_request(following)
        _write(out, following)
    return [p["photo_id"] for p in kept]


def accepted_photos(manifest: Path, verdicts: Sequence[str]) -> set[str]:
    """The photos the SGV accepted in any of these folders: one per matcher that ran on the
    manifest's pairs (EPIC-112: the sparse one, then the semi-dense one)."""
    accepted: set[str] = set()
    for folder in verdicts:
        _, found = _attempts(manifest, Path(folder), 1)
        accepted |= {k for k, v in found.items() if any(a.verdict == "accepted" for a in v)}
    return accepted


def next_file(previous: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: search, out, manifest, verdicts (a list; the last two together, or neither)."""
    try:
        request = load(previous, "pedido")
        parse_scene_request(request)
        out = Path(options["out"])
        if out.exists():
            raise corpus.CorpusError(f"{out.name} já existe")
        search = Path(options["search"])
        found = load(search / SEARCH if search.is_dir() else search, "busca")
        if found.get("request_sha256") != digest(request):
            raise corpus.CorpusError("a busca não é a deste pedido (request_sha256)")
        tried = _tried(found)
        if (options.get("manifest") is None) != (not options.get("verdicts")):
            raise corpus.CorpusError("--manifest e --verdicts vêm juntos")
        accepted: set[str] = set()
        if options.get("manifest") is not None:
            accepted = accepted_photos(Path(options["manifest"]), options["verdicts"])
        kept, dropped = cs.next_photos(request["photos"], tried, accepted)
        if kept:
            following = {**request, "photos": kept}
            parse_scene_request(following)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    report = {"ok": True, "photos": [{"photo_id": p["photo_id"],
                                      "exclude_sources": p["exclude_sources"]} for p in kept],
              "dropped": dropped, "written": str(out) if kept else None}  # fmt: skip
    if not kept:
        return report, NOTHING
    _write(out, following)
    return report, OK


def _round(given: Sequence[str], number: int) -> Any:
    if len(given) != 2:
        raise corpus.CorpusError(f"rodada {number}: --round MANIFESTO VEREDITOS")
    if list(given) == [NONE, NONE]:
        return {"round": number, "manifest_sha256": None, "sgv_profile": None}, {}
    if NONE in given:
        raise corpus.CorpusError(f"rodada {number}: manifesto e vereditos, ou - -")
    return _attempts(Path(given[0]), Path(given[1]), number)


def cascade_file(first: Path, rounds: Sequence[Sequence[str]], options: Mapping[str, Any]) -> Any:
    """`first`: the first round's request; `rounds`: [manifest, verdicts] in order;
    `options`: out."""
    try:
        request = load(first, "pedido")
        parse_scene_request(request)
        out = Path(options["out"])
        if out.exists():
            raise corpus.CorpusError(f"{out.name} já existe")
        if not rounds:
            raise corpus.CorpusError("nenhuma rodada (--round)")
        entries: list[dict[str, Any]] = []
        attempts: dict[str, list[cs.Attempt]] = {p["photo_id"]: [] for p in request["photos"]}
        for number, given in enumerate(rounds, start=1):
            entry, found = _round(given, number)
            entries.append(entry)
            for image, tried in found.items():
                if image not in attempts:
                    raise corpus.CorpusError(f"rodada {number}: {image} não está no pedido")
                attempts[image].extend(tried)
        document = cs.cascade_document(request["lot_id"], entries, attempts)
        cs.parse_cascade(document)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    _write(out, document)
    summary = document["summary"]
    complete = summary["accepted"] == summary["photos"]
    return {"ok": True, "summary": summary, "written": str(out)}, OK if complete else NOTHING
