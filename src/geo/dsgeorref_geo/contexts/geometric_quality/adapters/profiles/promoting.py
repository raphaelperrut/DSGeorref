"""`dsgeorref ops quality-profile-promote OFFICIAL ID@VERSION --report REPORT --decision
DECISION --by NAME --reason TEXT` (EPIC-025 Lote 4, REQ-QUAL-004, BP-002, decision D4).

Makes a candidate of the official registry official, only with both pieces of evidence:
- the calibration report (`ops sgv-calibrate`, development split) that the profile's
  `calibration` names by SHA-256, of the same corpus, measured with exactly this
  profile's limits, thresholds and measurement, by this verifier version, and within its
  false accept budget;
- the decision of `ops corpus-gate` (saved to a file): PROMOTE, on a split other than
  development, of the same corpus, about this very candidate. The gate's candidate
  SHA-256 binds the matching profile the report names, this profile's SHA-256 and the
  verifier version, so a decision about another threshold set is refused.
Promoting retires the official version of the same id it supersedes. The event records
the SHA-256 of both documents. Exit 0 promoted; 3 refused (nothing written); 1 unusable.
"""

import json
from pathlib import Path
from typing import Any

from ...domain.corpus.benchmark import candidate_identity
from ...domain.sgv import VERIFIER_VERSION, SgvError, check_report, digest, thresholds
from .commands import commit_event, event_record
from .store import OK, Report, Unusable, find_entry, guarded, open_registry, read_json

DEVELOPMENT = "development"


def _check_report(profile: Any, report: dict[str, Any]) -> str:
    sha = check_report(report)
    calibration = profile.calibration
    if profile.provisional or calibration is None:
        raise SgvError("perfil provisório não é promovido: falta a calibração")
    if calibration.report_sha256 != sha:
        raise SgvError("o relatório não é o que a calibração do perfil cita (SHA-256)")
    if (report["corpus_id"], report["corpus_digest"]) != (
        calibration.corpus_id,
        calibration.corpus_digest,
    ):
        raise SgvError("o relatório é de outro corpus que o da calibração")
    if report["thresholds"] != json.loads(json.dumps(thresholds(profile))):
        raise SgvError("o relatório mediu outros limiares que os deste perfil")
    if report["verifier_version"] != VERIFIER_VERSION:
        raise SgvError("o relatório é de outra versão do verificador")
    if not report["within_budget"]:
        raise SgvError(f"falsos aceites além do orçamento: {report['false_accepts']}")
    return sha


def _check_decision(profile: Any, report: dict[str, Any], decision: dict[str, Any]) -> str:
    try:
        if decision["decision"] != "PROMOTE" or decision["problems"] or decision["failed"]:
            raise SgvError("o gate de promoção não decidiu PROMOTE")
        if decision["split"] == DEVELOPMENT:
            raise SgvError("a promoção se decide fora de development")
        if decision["corpus_digest"] != report["corpus_digest"]:
            raise SgvError("a decisão do gate é de outro corpus")
        expected = candidate_identity(
            report["matching_profile"], {"sha256": profile.sha256}, VERIFIER_VERSION
        )
        if decision["candidate"]["sha256"] != expected["sha256"]:
            raise SgvError(
                "a decisão do gate é sobre outro candidato "
                "(perfil de matching, perfil do SGV ou verificador)"
            )
    except (KeyError, TypeError) as error:
        raise SgvError(f"decisão do gate malformada: {error}") from error
    return digest(decision)


def promote_file(
    official: Path,
    ref: str,
    evidence: tuple[Path, Path],
    by: str,
    reason: str,
    at: str | None = None,
) -> Report:
    """`evidence`: the calibration report and the gate decision files."""

    def work() -> Report:
        opened = open_registry(official)
        if opened.registry.kind != "official":
            raise Unusable("só o registro oficial promove perfis")
        entry = find_entry(opened.entries, ref)
        report, decision = read_json(evidence[0], "relatório"), read_json(evidence[1], "decisão")
        report_sha = _check_report(entry.profile, report)
        decision_sha = _check_decision(entry.profile, report, decision)
        event = event_record("promoted", entry.profile, None, by, reason, at)
        event["evidence"] = {
            "calibration_report_sha256": report_sha,
            "gate_decision_sha256": decision_sha,
        }
        commit_event(official, opened, event)
        return {
            "ok": True,
            "promoted": ref,
            "evidence": event["evidence"],
            "split": decision["split"],
        }, OK

    return guarded(work)
