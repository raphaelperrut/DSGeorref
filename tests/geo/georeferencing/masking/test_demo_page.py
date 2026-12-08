"""EPIC-045: the demonstration page (infra/demos/mascara-analitica) writes corrections that
`ops mask-correct` accepts. Its pure logic, between the <correction> markers, runs in node
with what a person would draw on the preview, and the file it gives is applied for real."""

import hashlib
import json
import shutil
import subprocess  # nosec B404: runs the page's own script in node, no shell
import warnings
from pathlib import Path

import jsonschema
import pytest
import rasterio
from conftest import EMPTY
from dsgeorref_geo.contexts.georeferencing.adapters.masking.commands import (
    mask_build_file,
    mask_correct_file,
    mask_preview_file,
)
from rasterio.errors import NotGeoreferencedWarning

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
PAGE = ROOT / "infra/demos/mascara-analitica/index.html"
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/mascara-analitica"
NODE = shutil.which("node")


def _page_logic() -> str:
    text = PAGE.read_text(encoding="utf-8")
    start, end = text.index("// <correction>"), text.index("// </correction>")
    return text[start:end]


def _build(payload: dict) -> dict:
    script = _page_logic() + "\nprocess.stdout.write(JSON.stringify(buildCorrection("
    script += json.dumps(payload) + ")));\n"
    done = subprocess.run(  # nosec B603: fixed executable, script from the repository
        [NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30
    )
    return json.loads(done.stdout)


def test_the_page_never_reaches_out() -> None:
    text = PAGE.read_text(encoding="utf-8")
    assert "fetch(" not in text and "XMLHttpRequest" not in text and "innerHTML" not in text


@pytest.mark.skipif(NODE is None, reason="node indisponível")
def test_what_the_page_writes_is_what_mask_correct_applies(scanned, tmp_path: Path) -> None:
    first = tmp_path / "v1"
    assert (
        mask_build_file(scanned.path, CONTRACT / "examples/mask-profile.example.json", first)[1]
        == 0
    )
    report, code = mask_preview_file(first, scanned.path, tmp_path / "p.png", 500)
    assert code == 0
    # A cloud drawn on the preview, in preview pixels, and one stray open stroke.
    cloud = [[225, 125], [275, 125], [275, 162.5], [225, 162.5]]
    payload = {
        "parent": report["mask_sha256"],
        "author": "Owner",
        "reason": "nuvem",
        "created": "2026-12-08",
        "scale": report["scale"],
        "width": 2000,
        "height": 1800,
        "polygons": [
            {"cls": "empty_border", "points": cloud},
            {"cls": "terrain", "points": [[1, 1]]},
        ],
    }
    built = _build(payload)
    assert built["problems"] == []
    document = built["document"]
    jsonschema.validate(
        document, json.loads((CONTRACT / "mask-correction.schema.json").read_text())
    )
    assert len(document["polygons"]) == 1  # the open stroke is dropped
    assert document["polygons"][0]["points"][0] == pytest.approx([900, 500], abs=0.01)
    path = tmp_path / "correcao.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    new, code = mask_correct_file(first, path, tmp_path / "v2")
    assert (
        code == 0
        and new["corrections"][0]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    )
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(tmp_path / "v2" / "analysis-mask.tif") as src,
    ):
        classes = src.read(1)
    assert (classes[500:650, 900:1100] == EMPTY).all()  # the cloud, in photo pixels


@pytest.mark.skipif(NODE is None, reason="node indisponível")
def test_the_page_says_what_is_missing() -> None:
    built = _build(
        {
            "parent": "",
            "author": " ",
            "reason": "",
            "created": "",
            "scale": 0,
            "width": 0,
            "height": 0,
            "polygons": [],
        }
    )
    assert len(built["problems"]) == 6
