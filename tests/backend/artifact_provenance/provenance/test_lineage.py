"""EPIC-026 Lote 2: lineage across provenance documents and `ops provenance-check`
(REQ-ART-001: artifacts have hash, origin, project, retention and lineage)."""

import copy
import io
import json
from pathlib import Path
from typing import Any

import pytest
from dsgeorref.contexts.artifact_provenance.adapters.provenance.checking import check_folder
from dsgeorref.contexts.artifact_provenance.domain import provenance as prov
from dsgeorref.contexts.operator_experience.adapters.cli import main

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/artifact_provenance/dat/proveniencia-e-lineage-de-artefatos"
EXAMPLE = json.loads((CONTRACT / "examples/provenance.example.json").read_text(encoding="utf-8"))
TARGET, REFERENCE = "1" * 64, "2" * 64
ASSETS = [prov.Asset("ast10-03702", "ast10", TARGET)]
Doc = dict[str, Any]


def document(
    set_id: str, outputs: list[str], inputs: list[tuple[str, str, str]], **changes: Any
) -> Doc:
    """A provenance document: `inputs` as (origin kind, origin id, sha256)."""
    doc = copy.deepcopy(EXAMPLE)
    doc["artifact_set"]["id"] = set_id
    doc["artifact_set"]["items"] = [
        {"name": f"{set_id}/{i}.json", "media_type": "application/json", "sha256": sha}
        for i, sha in enumerate(outputs)
    ]
    doc["inputs"] = [
        {
            "role": f"entrada-{i}",
            "name": origin,
            "sha256": sha,
            "origin": {"kind": kind, "id": origin},
        }
        for i, (kind, origin, sha) in enumerate(inputs)
    ]
    for key, value in changes.items():
        if key == "retention":
            doc["artifact_set"]["retention"] = value
        elif key == "status":
            doc["outcome"] = {"status": value, "verdict": None}
        else:
            doc["artifact_set"][key] = value
    return doc


def chain() -> list[Doc]:
    """georef (from a project asset and an external reference) → verify → report."""
    return [
        document(
            "georef",
            ["a" * 64],
            [("asset", "ast10-03702", TARGET), ("external", "cbers4a", REFERENCE)],
        ),
        document("verify", ["b" * 64], [("artifact_set", "georef", "a" * 64)]),
        document(
            "report",
            ["c" * 64],
            [("artifact_set", "verify", "b" * 64), ("artifact_set", "georef", "a" * 64)],
        ),
    ]


def check(
    documents: list[Doc], assets: list[prov.Asset] = ASSETS
) -> tuple[dict[str, prov.Node], list[str]]:
    return prov.check_lineage([prov.parse_provenance(d) for d in documents], assets)


def test_artifact_lineage_consistency() -> None:
    """REQ-ART-001 canonical test: every set has hash, origin, project, retention and a
    lineage whose every link resolves to a known asset or a described, succeeded set of
    the same project, with the same SHA-256, without cycles."""
    nodes, problems = check(chain())
    assert problems == []
    assert nodes["georef"].assets == ["ast10-03702"] and nodes["georef"].external == ["cbers4a"]
    assert nodes["verify"].parent_sets == ["georef"]
    assert nodes["report"].parent_sets == ["verify", "georef"]
    for node in nodes.values():
        p = node.provenance
        assert p.sha256 and p.project == "ast10" and p.retention in ("project", "pinned")
        assert p.runner.runner_id and all(i.sha256 for i in p.items)


BROKEN = {
    "set_described_twice": lambda docs: docs.append(copy.deepcopy(docs[0])),
    "unknown_asset": lambda docs: docs[0]["inputs"][0]["origin"].update(id="ast10-9999"),
    "asset_other_sha": lambda docs: docs[0]["inputs"][0].update(sha256="d" * 64),
    "asset_other_project": lambda docs: docs[0]["artifact_set"].update(project="outro"),
    "undescribed_parent": lambda docs: docs[1]["inputs"][0]["origin"].update(id="nada"),
    "parent_did_not_produce": lambda docs: docs[1]["inputs"][0].update(sha256="e" * 64),
    "parent_failed": lambda docs: docs[0].update(outcome={"status": "failed", "verdict": None}),
    "parent_other_project": lambda docs: [
        d["artifact_set"].update(project="outro") for d in docs[1:2]
    ],
    "pinned_from_unpinned": lambda docs: docs[2]["artifact_set"].update(retention="pinned"),
    "cycle": lambda docs: docs[0]["inputs"].append(
        {
            "role": "volta",
            "name": "report",
            "sha256": "c" * 64,
            "origin": {"kind": "artifact_set", "id": "report"},
        }
    ),
}


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_a_broken_lineage_is_reported(case: str) -> None:
    docs = chain()
    BROKEN[case](docs)
    _, problems = check(docs)
    assert problems, case


def test_a_pinned_chain_is_fine() -> None:
    docs = [d | {} for d in chain()]
    for d in docs:
        d["artifact_set"]["retention"] = "pinned"
    assert check(docs)[1] == []


def test_the_cycle_is_named() -> None:
    docs = chain()
    BROKEN["cycle"](docs)
    problems = check(docs)[1]
    assert any(
        p.startswith("ciclo de lineage: ") and "georef" in p and "report" in p for p in problems
    )


def _folder(tmp_path: Path, docs: list[Doc]) -> Path:
    folder = tmp_path / "prov"
    folder.mkdir()
    for d in docs:
        (folder / f"{d['artifact_set']['id']}.json").write_text(json.dumps(d), encoding="utf-8")
    return folder


def _assets(tmp_path: Path) -> Path:
    path = tmp_path / "assets.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "assets": [{"id": a.id, "project": a.project, "sha256": a.sha256} for a in ASSETS],
            }
        ),
        encoding="utf-8",
    )
    return path


def run(*argv: str) -> tuple[int, dict[str, Any]]:
    out, err = io.StringIO(), io.StringIO()
    code = main.main(
        ["ops", "provenance-check", *argv],
        {"DSGEOREF_LANGUAGE": "pt-BR"},
        out,
        err,
        session=lambda _e: None,
    )
    return code, json.loads(out.getvalue()) if out.getvalue() else {}


def test_the_command_checks_a_folder(tmp_path: Path) -> None:
    folder, assets = _folder(tmp_path, chain()), _assets(tmp_path)
    code, report = run(str(folder), "--assets", str(assets))
    assert code == 0 and report["documents"] == 3 and report["problems"] == []
    assert {r["artifact_set"]: r["parent_sets"] for r in report["artifact_sets"]}["report"] == [
        "verify",
        "georef",
    ]
    code, report = run(str(folder))  # asset inputs and no --assets: not taken on trust
    assert code == 3 and "--assets" in report["problems"][-1]


def test_unreadable_documents_and_unusable_inputs(tmp_path: Path) -> None:
    folder = _folder(tmp_path, chain())
    (folder / "lixo.json").write_text('{"schema_version": "9"}', encoding="utf-8")
    report, code = check_folder(folder, _assets(tmp_path))
    assert code == 3 and report["problems"][0].startswith("lixo.json")
    empty = tmp_path / "vazia"
    empty.mkdir()
    assert check_folder(empty)[1] == 1
    bad_assets = tmp_path / "ruins.json"
    bad_assets.write_text('{"schema_version": "1.0.0", "assets": [{"id": "x"}]}', encoding="utf-8")
    assert check_folder(folder, bad_assets)[1] == 1
