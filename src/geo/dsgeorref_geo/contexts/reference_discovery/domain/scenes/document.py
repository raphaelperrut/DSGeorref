"""The result of a reference scene search, `reference-search` 1.0.0 (EPIC-059 Lote 1,
ADR-068 D6, REQ-SRC-004).

It names the request and the profile by the SHA-256 of their canonical JSON, the epoch, and
holds what the search did (selection.py): the steps, with each catalogue query and the
scenes it answered, the ranking with each criterion's contribution and the reasons a scene
was not chosen, every scene seen, the scenes chosen, each photo's coverage, the budget used
against the profile's and why it stopped. Read back, it is searched again with the queries
it recorded as the catalogue's answers: a result that differs from what its request, profile
and answers give is refused (fail-closed). The same request and answers give the same
result: the search is reproducible.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from ..search.fields import HEX64, digest
from .errors import SceneError
from .geometry import Box
from .profile import Source, SourceSearchProfile, parse_source_profile
from .request import Scene, SceneRequest, parse_scene, parse_scene_request
from .selection import Fetch, search

RESULT_VERSION = "1.0.0"
KEYS: tuple[str, ...] = (
    *("schema_version", "search_id", "created_at", "request_sha256", "profile", "epoch"),
    *("budget", "steps", "scenes", "chosen", "photos", "used", "stop"),
)


def result_document(
    head: Mapping[str, str], request: Mapping[str, Any], profile: Mapping[str, Any], fetch: Fetch
) -> dict[str, Any]:
    """Search, and the `reference-search` document of it; `head`: search_id, created_at."""
    found = parse_scene_request(request)
    chosen = parse_source_profile(profile)
    body = search(found, chosen, fetch)
    return _document(head, request, profile, found, chosen, body)


def _document(
    head: Mapping[str, str],
    request: Mapping[str, Any],
    profile: Mapping[str, Any],
    found: SceneRequest,
    chosen: SourceSearchProfile,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    budget = chosen.budget
    return {
        "schema_version": RESULT_VERSION,
        "search_id": str(head["search_id"]),
        "created_at": str(head["created_at"]),
        "request_sha256": digest(request),
        "profile": {
            "profile_id": chosen.profile_id,
            "profile_version": chosen.profile_version,
            "sha256": digest(profile),
            "provisional": chosen.provisional,
        },
        "epoch": None if found.epoch is None else list(found.epoch),
        "budget": {"queries": budget.queries, "scenes": budget.scenes, "bytes": budget.bytes},
        **body,
    }


def _replay(document: Mapping[str, Any]) -> Fetch:
    """The catalogue's answers as the document recorded them, in the order they were asked."""
    scenes = {s["scene_id"]: parse_scene(s) for s in document["scenes"]}
    queries = iter([q for step in document["steps"] for q in step["queries"]])

    def fetch(
        source: Source, box: Box, years: tuple[int, int] | None, cloud: float
    ) -> Sequence[Scene]:
        query = next(queries, None)
        asked = {
            "source_id": source.source_id,
            "bbox": [round(v, 6) for v in box],
            "years": None if years is None else list(years),
            "max_cloud": cloud,
        }
        if query is None or {k: query[k] for k in asked} != asked:
            raise SceneError("resultado da busca: as consultas não conferem com o pedido")
        return [scenes[i] for i in query["scenes"]]

    return fetch


def parse_reference_search(
    document: Any, request: Mapping[str, Any], profile: Mapping[str, Any]
) -> dict[str, Any]:
    """A stored `reference-search` document, searched again from its recorded answers with
    the request and profile it names (fail-closed)."""
    if not isinstance(document, Mapping) or set(document) != set(KEYS):
        raise SceneError(f"resultado da busca: campos devem ser exatamente {', '.join(KEYS)}")
    if document["schema_version"] != RESULT_VERSION:
        raise SceneError(f"resultado da busca: versão {RESULT_VERSION} esperada")
    if document["request_sha256"] != digest(request) or not HEX64.match(
        str(document["request_sha256"])
    ):
        raise SceneError("resultado da busca: o pedido não é o que ele cita")
    try:
        again = result_document(document, request, profile, _replay(document))
    except (KeyError, TypeError) as error:
        raise SceneError(f"resultado da busca malformado: {error}") from error
    if again != dict(document):
        raise SceneError("resultado da busca: não é o que o pedido, o perfil e as respostas dão")
    return again
