"""An SGV report read by the SGV's own reader, for the publication gate (EPIC-046 Lote 2).

The publisher of BC-013 never trusts a JSON that merely says `accepted`: the report must
be a valid sgv-verdict 2.0.0, whose verdict is the one its gates imply."""

from typing import Any

from ...domain.sgv.reading import parse_verdict


def parse_sgv(document: Any) -> dict[str, Any]:
    verdict = parse_verdict(document)
    return {"verdict": verdict.verdict, "candidate_sha256": verdict.candidate_sha256}
