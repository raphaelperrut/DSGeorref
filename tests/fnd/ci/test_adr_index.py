"""The ADR index lists every ADR with a state coherent with its file (audit item 2).

An agent must not follow a rule an ADR no longer holds: the index is where it checks,
so it may not miss an ADR nor call vigente one whose file says Superseded.
"""

import re
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
ADRS = ROOT / "docs/02-architecture/adrs"
ROW = re.compile(
    r"^\| \[(ADR-\d{3})\]\(([^)]+)\) \| [^|]+ \| (Vigente|Vigente em parte|Superada) \|"
)
# Partly superseded by the #1047 decision, as GOVERNANCE.md records.
PARTLY = {"ADR-007", "ADR-059", "ADR-060"}


def index():
    rows = {}
    for line in (ADRS / "README.md").read_text(encoding="utf-8").splitlines():
        match = ROW.match(line)
        if match:
            adr, target, state = match.groups()
            assert adr not in rows, adr
            rows[adr] = (target, state)
    return rows


def status(path):
    match = re.search(r"^- \*\*Status:\*\* `([^`]+)`", path.read_text(encoding="utf-8"), re.M)
    assert match, path.name
    return match.group(1)


def test_every_adr_is_in_the_index_and_links_to_its_file():
    files = {
        path.name.split("-", 2)[0] + "-" + path.name.split("-", 2)[1]: path
        for path in ADRS.glob("ADR-*.md")
    }
    rows = index()
    assert set(rows) == set(files)
    for adr, (target, _state) in rows.items():
        assert target == files[adr].name, adr


def test_the_state_follows_the_file_and_governance():
    rows = index()
    governance = (ROOT / "GOVERNANCE.md").read_text(encoding="utf-8")
    for adr, (target, state) in rows.items():
        declared = status(ADRS / target)
        if declared.startswith("Superseded"):
            assert state == "Superada", adr
            assert adr not in PARTLY, adr
        elif adr in PARTLY:
            assert state == "Vigente em parte", adr
            assert adr in governance, adr
        else:
            assert state == "Vigente", adr
