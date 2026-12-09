"""EPIC-048 Lote 2: the review page (infra/demos/metadados-marginais) writes reviews that
`ops metadata-review` applies. Its pure logic, between the <review> markers, runs in node
with what a person would decide on the page, and the file it gives is applied for real."""

import json
import shutil
import subprocess  # nosec B404: runs the page's own script in node, no shell
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.georeferencing.adapters.marginal.commands import (
    metadata_review_file,
)

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
PAGE = ROOT / "infra/demos/metadados-marginais/index.html"
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/metadados-marginais"
EXAMPLES = CONTRACT / "examples"
NODE = shutil.which("node")


def _build(payload: dict[str, Any]) -> dict[str, Any]:
    text = PAGE.read_text(encoding="utf-8")
    logic = text[text.index("// <review>") : text.index("// </review>")]
    script = logic + "\nprocess.stdout.write(JSON.stringify(buildReview("
    script += json.dumps(payload) + ")));\n"
    done = subprocess.run(  # nosec B603: fixed executable, script from the repository
        [NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30
    )
    built: dict[str, Any] = json.loads(done.stdout)
    return built


def test_the_page_never_reaches_out() -> None:
    text = PAGE.read_text(encoding="utf-8")
    assert "fetch(" not in text and "XMLHttpRequest" not in text and "innerHTML" not in text


@pytest.mark.skipif(NODE is None, reason="node indisponível")
def test_what_the_page_writes_is_what_metadata_review_applies(tmp_path: Path) -> None:
    review = json.loads((EXAMPLES / "metadata-review.example.json").read_text("utf-8"))
    parent = EXAMPLES / "marginal-metadata.example.json"
    payload = {
        "parent": review["parent_sha256"],  # the page hashes the file it opened
        "author": " Owner ",
        "reason": "conferido com a foto",
        "created": "2026-12-09",
        "fields": json.loads(parent.read_text("utf-8"))["fields"],
        "decisions": {
            "7": {"action": "reject"},
            "0": {"action": "accept"},
            "5": {"action": "accept"},
            "4": {"action": "edit", "raw": " 12/05/1965 "},
        },
        "additions": [
            {"name": "time", "raw": "10h35", "region": "r004"},
            {"name": "free_text", "raw": "SERVIÇO GEOGRÁFICO", "region": ""},
        ],
    }
    built = _build(payload)
    assert built["problems"] == [] and built["document"] == review
    jsonschema.validate(
        built["document"], json.loads((CONTRACT / "metadata-review.schema.json").read_text())
    )
    path = tmp_path / "revisao.json"
    path.write_text(json.dumps(built["document"]), encoding="utf-8")
    new, code = metadata_review_file(parent, path, tmp_path / "v2.json")
    expected = json.loads((EXAMPLES / "marginal-metadata-revisado.example.json").read_text())
    assert code == 0 and new["document"] == expected


@pytest.mark.skipif(NODE is None, reason="node indisponível")
def test_the_page_says_what_is_missing() -> None:
    fields = json.loads((EXAMPLES / "marginal-metadata.example.json").read_text("utf-8"))
    built = _build(
        {
            "parent": "",
            "author": " ",
            "reason": "",
            "created": "",
            "fields": fields["fields"],
            "decisions": {"4": {"action": "accept"}, "6": {"action": "edit", "raw": " "}},
            "additions": [{"name": "scale", "raw": "1:5000", "region": None}],
        }
    )
    assert len(built["problems"]) == 7
    empty = _build({"parent": "ab" * 32, "author": "a", "reason": "b", "created": "2026-12-09"})
    assert empty["problems"] == ["revise ao menos um campo"]
