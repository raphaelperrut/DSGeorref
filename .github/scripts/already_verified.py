"""Decide whether this exact tree was already verified, so the full suite can be skipped.

push to main: a pull_request run verifies the merge of the PR head into the base it
names in its title ("PR #N · base <sha>"). If merging that head into that base gives the
very tree now on main, the suite already ran on it: running again proves nothing new.
schedule: the nightly run (scale tests included) skips a commit it already verified.

Any doubt (no PR, no successful run, a different tree, an API or git error) means
"not verified", and the full suite runs. Writes verified=true|false to $GITHUB_OUTPUT.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable

SHA = re.compile(r"[0-9a-f]{40}")
TITLE_BASE = re.compile(r"· base ([0-9a-f]{40})\b")
WORKFLOW = "ci.yml"


def git(*arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], check=True, capture_output=True, text=True
    ).stdout.strip()


def api(path: str) -> object:
    output = subprocess.run(
        ["gh", "api", "-H", "Accept: application/vnd.github+json", path],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(output)


def tested_bases(titles: Iterable[str]) -> list[str]:
    """The bases named by the titles of successful pull_request runs."""
    return [match.group(1) for title in titles if (match := TITLE_BASE.search(title))]


def merged_tree(base: str, head: str) -> str | None:
    """The tree of merging head into base, as the pull_request run tested it."""
    try:
        return git("merge-tree", "--write-tree", base, head).splitlines()[0]
    except (subprocess.CalledProcessError, IndexError):
        return None  # a conflict, or an object we do not have: not verified


def same_tree(
    tree: str, head: str, bases: Iterable[str], merge: Callable[[str, str], str | None]
) -> bool:
    return any(merge(base, head) == tree for base in bases if SHA.fullmatch(base))


def push_verified(repository: str, sha: str) -> tuple[bool, str]:
    pulls = api(f"repos/{repository}/commits/{sha}/pulls")
    heads = [pull["head"]["sha"] for pull in pulls if isinstance(pull, dict)]  # type: ignore[attr-defined]
    if not heads:
        return False, "no pull request for this commit"
    tree = git("rev-parse", f"{sha}^{{tree}}")
    for head in heads:
        runs = api(
            f"repos/{repository}/actions/workflows/{WORKFLOW}/runs"
            f"?event=pull_request&status=success&head_sha={head}&per_page=20"
        )
        titles = [run["display_title"] for run in runs["workflow_runs"]]  # type: ignore[index]
        if same_tree(tree, head, tested_bases(titles), merged_tree):
            return True, f"tree {tree} was verified by the pull request of {head}"
    return False, "no successful pull_request run tested this tree"


def nightly_verified(repository: str, sha: str) -> tuple[bool, str]:
    runs = api(
        f"repos/{repository}/actions/workflows/{WORKFLOW}/runs"
        f"?event=schedule&status=success&head_sha={sha}&per_page=1"
    )
    if runs["workflow_runs"]:  # type: ignore[index]
        return True, f"{sha} already passed the nightly run"
    return False, "main changed since the last successful nightly run"


def main() -> int:
    event, repository, sha = (
        os.environ["GITHUB_EVENT_NAME"],
        os.environ["GITHUB_REPOSITORY"],
        os.environ["GITHUB_SHA"],
    )
    try:
        decide = {"push": push_verified, "schedule": nightly_verified}[event]
        verified, reason = decide(repository, sha)
    except Exception as error:  # any doubt runs the suite
        verified, reason = False, f"could not decide ({type(error).__name__}): running"
    print(f"verified={str(verified).lower()}: {reason}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"verified={str(verified).lower()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
