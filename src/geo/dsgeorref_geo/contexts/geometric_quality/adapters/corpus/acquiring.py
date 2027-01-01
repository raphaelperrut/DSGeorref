"""The acquisition policy on a round of the search (EPIC-060 Lote 2, ADR-069).

`reference-plan` decides each scene it shows by the policy (`decide`, D4, D5, D7), binds the
preview to the policy (`preview_sha256`), writes the operator's consent when asked for it
(`consentimento.json`, D3) and starts the round's ledger (`aquisicao.json`, D2): searched,
selected, previewed, then consented, blocked or not acquired. `reference-prepare --plan`
reads them back: it downloads only what the policy allows by itself (`automatic`) or the
consent covers (`Permits`), refuses a plan whose preview or policy changed, and appends to
the same ledger what it downloaded, what the operator's folder provided and what it used.
"""

import json
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import acquisition as aq
from dsgeorref_geo.contexts.reference_discovery.domain.search.fields import digest

from .alternative_manifest import file_digest
from .checking import load

LEDGER, CONSENT = "aquisicao.json", "consentimento.json"
GETS = ("automatic", "needs_consent")


def now() -> str:
    return datetime.now(UTC).astimezone().isoformat(timespec="seconds")


def read_policy(path: Path) -> tuple[aq.AcquisitionPolicy, str]:
    document = load(path, "política de aquisição")
    return aq.parse_acquisition_policy(document), digest(document)


def decide_rows(rows: list[dict[str, Any]], policy: aq.AcquisitionPolicy) -> None:
    """Each row's `acquisition`: what the policy does with it (have: the operator's folder or
    a file already here, D7)."""
    items = [aq.Item(r["scene_id"], r["source_id"], r["availability"], r["bytes"],
                     "operator_folder" if r["action"] == "have" else "catalogue")
             for r in rows]  # fmt: skip
    for row, outcome in zip(rows, aq.decide(items, policy), strict=True):
        row["acquisition"] = {"action": outcome.action, "reason": outcome.reason}


def preview_sha256(search_id: Any, policy_sha: str, rows: Iterable[Mapping[str, Any]]) -> str:
    """The SHA-256 of what the preview shows: a changed scene, size or decision is another
    preview, and the consent given to the first does not hold for it (D3)."""
    shown = [{k: r[k] for k in ("scene_id", "source_id", "role", "action", "bytes",
                                "availability", "acquisition")}
             | {"files": [f["name"] for f in r["files"]]} for r in rows]  # fmt: skip
    return digest({"search_id": search_id, "policy_sha256": policy_sha, "scenes": shown})


def plan_head(request: Mapping[str, Any], search: Mapping[str, Any], policy_sha: str,
              rows: list[dict[str, Any]]) -> dict[str, Any]:  # fmt: skip
    preview = preview_sha256(search.get("search_id"), policy_sha, rows)
    return {"lot_id": request["lot_id"], "policy_sha256": policy_sha,
            "search_sha256": digest(search), "preview_sha256": preview}  # fmt: skip


def who(by: str | None, ask: Callable[[str, str | None], str], needed: bool) -> str:
    """Who consents: `--by`, or asked (a consent never goes without a name, D3); "" when
    nothing is consented to."""
    if not needed:
        return ""
    name = (by or ask("Quem autoriza o download (nome)", None)).strip()
    if not name:
        raise aq.AcquisitionError("consentimento sem quem autoriza")
    return name


def plan_note(policy: aq.AcquisitionPolicy, head: Mapping[str, Any], by: str) -> dict[str, Any]:
    """The plan report's `acquisition`."""
    return {"policy_id": policy.policy_id, "mode": policy.mode,
            "policy_sha256": head["policy_sha256"], "preview_sha256": head["preview_sha256"],
            "consent": CONSENT if by else None, "ledger": LEDGER}  # fmt: skip


def close_plan(out: Path, head: Mapping[str, Any], rows: list[dict[str, Any]],
               decision: Mapping[str, Any], by: str) -> dict[str, str]:  # fmt: skip
    """Writes the consent (when given) and the round's ledger; the states."""
    consent = write_consent(out, head, decision["consent"], by) if by else None
    return plan_ledger(head, rows, consent, decision["decision"]).write(out)


def permits_for(options: Mapping[str, Any]) -> "Permits | None":
    """`--plan` with its `--acquisition-policy`; `--download` never without them."""
    if options.get("plan"):
        if not options.get("acquisition_policy"):
            raise aq.AcquisitionError("--plan exige --acquisition-policy")
        return Permits(Path(options["plan"]), Path(options["acquisition_policy"]))
    if options.get("download"):
        raise aq.AcquisitionError("--download exige --plan e --acquisition-policy (ADR-069)")
    return None


class Ledger:
    def __init__(self, lot_id: str, policy_sha: str, entries: list[dict[str, Any]]) -> None:
        self.lot_id, self.policy_sha, self.entries = lot_id, policy_sha, entries

    def add(self, row: Mapping[str, Any], state: str, evidence: Mapping[str, Any]) -> None:
        self.entries.append({"seq": len(self.entries) + 1, "scene_id": row["scene_id"],
                             "source_id": row["source_id"], "state": state, "at": now(),
                             "evidence": dict(evidence)})  # fmt: skip

    def write(self, out: Path) -> dict[str, str]:
        document = {"schema_version": aq.LEDGER_VERSION, "lot_id": self.lot_id,
                    "policy_sha256": self.policy_sha, "entries": self.entries}  # fmt: skip
        states = aq.check_ledger(document)
        (out / LEDGER).write_text(_text(document), encoding="utf-8")
        return states


def _text(document: Any) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def plan_ledger(head: Mapping[str, Any], rows: list[dict[str, Any]],
                consent: Mapping[str, Any] | None, decision: str) -> Ledger:  # fmt: skip
    """`head`: lot_id, policy_sha256, search_sha256, preview_sha256. Each scene shown:
    searched, selected and previewed; then consented (the consent covers it), blocked, or
    not acquired (the policy's `none`, behind an account, or left to the operator)."""
    ledger = Ledger(str(head["lot_id"]), str(head["policy_sha256"]), [])
    consented = set() if consent is None else set(consent["scenes"])
    search = {"search_sha256": head["search_sha256"]}
    for row in rows:
        ledger.add(row, "searched", search)
        ledger.add(row, "selected", search)
        ledger.add(row, "previewed", {"preview_sha256": head["preview_sha256"]})
        action, reason = row["acquisition"]["action"], row["acquisition"]["reason"]
        if action == "blocked":
            ledger.add(row, "blocked", {"reason": reason})
        elif consent is not None and row["scene_id"] in consented:
            ledger.add(row, "consented", {"consent_sha256": digest(consent)})
        elif action in ("operator", "not_acquired"):
            ledger.add(row, "not_acquired", {"reason": reason})
        elif action in GETS and decision != "download":
            ledger.add(row, "not_acquired", {"reason": "deixada para a pasta do operador"})
    return ledger


def write_consent(out: Path, head: Mapping[str, Any], scenes: list[str], by: str) -> Any:
    document = aq.consent_document(head["preview_sha256"], head["policy_sha256"], scenes, by,
                                   now())  # fmt: skip
    aq.parse_consent(document)
    (out / CONSENT).write_text(_text(document), encoding="utf-8")
    return document


class Permits:
    """What `reference-prepare` may download, read from the round's plan (D3, D4)."""

    def __init__(self, plan_dir: Path, policy_path: Path) -> None:
        plan = load(plan_dir / "plano.json", "plano")
        head = plan.get("acquisition")
        if not isinstance(head, Mapping):
            raise aq.AcquisitionError("plano sem política de aquisição (reference-plan antigo)")
        _, policy_sha = read_policy(policy_path)
        if policy_sha != head["policy_sha256"]:
            raise aq.AcquisitionError("a política de aquisição não é a do plano")
        rows = plan["scenes_needed"]
        if preview_sha256(plan["search_id"], policy_sha, rows) != head["preview_sha256"]:
            raise aq.AcquisitionError("o plano mudou depois da prévia")
        self.rows = {r["scene_id"]: r for r in rows}
        needed = [r["scene_id"] for r in rows if r["acquisition"]["action"] == "needs_consent"]
        self.consented: set[str] = set()
        if (plan_dir / CONSENT).is_file():
            consent = load(plan_dir / CONSENT, "consentimento")
            self.consented = set(
                aq.check_consent(consent, head["preview_sha256"], policy_sha, needed)["scenes"]
            )
        ledger = load(plan_dir / LEDGER, "registro de aquisição")
        aq.check_ledger(ledger)
        self.ledger = Ledger(ledger["lot_id"], policy_sha, list(ledger["entries"]))
        self.files: dict[str, Path] = {}  # scene -> its own file, as it was used

    def refusal(self, scene_id: str) -> str | None:
        """Why a scene may not be downloaded (None: it may)."""
        row = self.rows.get(scene_id)
        if row is None:
            return "cena fora da prévia do plano"
        action, reason = row["acquisition"]["action"], row["acquisition"]["reason"]
        if action == "automatic" or scene_id in self.consented:
            return None
        if action == "needs_consent":
            return "download sem consentimento (responda 1 no reference-plan)"
        return f"a política de aquisição não baixa: {action} ({reason})"

    def report(self, out: Path, prepared: list[Mapping[str, Any]],
               came: Mapping[str, Any]) -> dict[str, Any]:  # fmt: skip
        """The prepare report's `acquisition`: each scene used is its reference, a mosaic's
        pieces that of the scene they complete. `came`: what was `downloaded`, and `reused`
        from the store (EPIC-061), which is not a download (D7)."""
        refs = {r["scene_id"]: out / "referencias" / f"{r['asset_id']}.tif" for r in prepared}
        refs |= {m["scene_id"]: refs[r["scene_id"]] for r in prepared for m in r["mosaic"]
                 if m["used"]}  # fmt: skip
        got = {d["scene_id"] for d in came["downloaded"]}
        kept = {d["scene_id"] for d in came["reused"]}
        return {"ledger": LEDGER, "states": self.finish(out, got, kept - got, refs)}

    def finish(
        self, out: Path, got: Iterable[str], kept: Iterable[str], used: Mapping[str, Path]
    ) -> Any:
        """Appends downloaded or provided, then used (scene -> its reference), and writes."""
        for scene_id, path in self.files.items():
            row, sha = self.rows.get(scene_id), file_digest(path)
            if row is None:
                continue
            if scene_id in got:
                automatic = row["acquisition"]["action"] == "automatic"
                evidence = {"sha256": sha, "availability": row["availability"]}
                self.ledger.add(row, "downloaded", evidence | {"automatic": automatic})
            elif scene_id in kept or row["acquisition"]["action"] == "have":
                self.ledger.add(row, "provided", {"sha256": sha})
            else:
                continue
            if scene_id in used:
                reference = file_digest(used[scene_id])
                self.ledger.add(row, "used", {"sha256": sha, "reference_sha256": reference})
        return self.ledger.write(out)
