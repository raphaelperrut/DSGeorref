"""`dsgeorref ops relative-mosaic-names FILE --notes DIR --policy FILE --out FILE` (EPIC-099 Lote
4, ADR-076 D5): where in Brazil are the names written on the photos still without a place.

FILE is the `noted-positions` (or the `anchored-mosaic`) that says which photos those are, and
--notes the readings. Each name is asked once of the IBGE's gazetteer (infra/sources/ibge-bngb),
through the same safe fetch as every source, under the egress policy: only the name leaves the
computer. A name that gets no answer is told and does not stop the others.

Writes `place-names` 1.0.0. Exit 0 every name was answered; 3 some was not, or there was none to
ask; 1 unusable input.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import quote

from ..domain.place_names import names_in, places_of
from ..domain.sources import EgressPolicy, SourceError, parse_policy
from .sources.addresses import Refused
from .sources.fetching import Resolver, fetch, system_resolver

OK, SOME, UNUSABLE = 0, 3, 1
VERSION = "1.0.0"
PROVIDER, HOST = "ibge-bngb", "servicodados.ibge.gov.br"
URL = f"https://{HOST}/api/v1/bngb/padrao/{{name}}/nomesgeograficos"
CREDIT = "IBGE, Banco de Nomes Geográficos do Brasil (BNGB)"


def _ask(name: str, policy: EgressPolicy, folder: Path, resolver: Resolver) -> list[list[Any]]:
    url = URL.format(name=quote(name, safe=""))
    result = fetch(url, policy, frozenset({HOST}), folder, resolver=resolver)
    try:
        return places_of(name, json.loads(result.path.read_text(encoding="utf-8")))
    finally:
        result.path.unlink(missing_ok=True)


def _photos(source: Path, notes: Path) -> list[dict[str, Any]]:
    """The names on each photo without a suggestion."""
    left = json.loads(source.read_text(encoding="utf-8"))["without_suggestion"]
    rows = []
    for name in sorted(r["name"] for r in left):
        path = notes / f"{name}.json"
        if path.is_file():
            terms = names_in(json.loads(path.read_text(encoding="utf-8")))
            rows.append({"name": name, "terms": terms})
    return rows


def names_file(
    source: Path, options: Mapping[str, Any], resolver: Resolver = system_resolver
) -> tuple[dict[str, Any], int]:
    """`options`: notes, policy, out."""
    try:
        out = Path(options["out"])
        if out.exists():
            raise SourceError(f"{out.name} já existe")
        policy = parse_policy(json.loads(Path(options["policy"]).read_text(encoding="utf-8")))
        if PROVIDER not in policy.allowed_providers:
            raise SourceError(f"a política de saída não autoriza {PROVIDER}")
        photos = _photos(source, Path(options["notes"]))
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    asked: dict[str, list[list[Any]]] = {}
    problems: dict[str, str] = {}
    with TemporaryDirectory() as folder:
        for name in sorted({t["text"] for p in photos for t in p["terms"]}):
            try:
                asked[name] = _ask(name, policy, Path(folder), resolver)
            except (Refused, OSError, ValueError, KeyError, TypeError) as error:
                problems[name] = str(error)
    for photo in photos:
        photo["terms"] = [t | {"places": asked.get(t["text"], [])} for t in photo["terms"]]
    document = {"schema_version": VERSION, "source": CREDIT, "photos": photos}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    report = {"ok": bool(asked) and not problems, "written": str(out), "source": CREDIT,
              "places": {name: len(found) for name, found in asked.items()},
              "problems": problems}  # fmt: skip
    return report, OK if report["ok"] else SOME
