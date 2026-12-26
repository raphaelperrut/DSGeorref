"""Arguments of the local `dsgeorref ops` commands, by family: corpus and georeferencing
(EPIC-021 to EPIC-024), QualityProfile registry (EPIC-025) and calibration (EPIC-025)."""

import argparse

from .language import Messages
from .ops_ortho import ORTHO_FAMILIES
from .ops_plans import plan_arguments
from .ops_server import server_arguments
from .ops_sources import source_arguments


def _mask_arguments(action: str, leaf: argparse.ArgumentParser, m: Messages) -> None:
    """The analysis mask (EPIC-045), the ArtifactSet (EPIC-046) and the marginal metadata
    (EPIC-048) commands."""
    if action == "mask-build":  # EPIC-045 Lote 1
        leaf.add_argument("photo", help=m("arg.mask_photo"))
        leaf.add_argument("--mask-profile", required=True, help=m("arg.mask_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.mask_out"))
        leaf.add_argument("--sha256", help=m("arg.mask_sha256"))
    elif action in ("mask-preview", "mask-correct"):  # EPIC-045 Lote 3
        leaf.add_argument("mask", help=m("arg.mask_folder"))
        if action == "mask-preview":
            leaf.add_argument("--photo", required=True, help=m("arg.mask_photo"))
            leaf.add_argument("--out", required=True, help=m("arg.preview_out"))
            leaf.add_argument("--max-px", type=int, default=1600, help=m("arg.preview_max_px"))
        else:
            leaf.add_argument("--correction", required=True, help=m("arg.mask_correction"))
            leaf.add_argument("--out", help=m("arg.correct_out"))
            leaf.add_argument("--target", help=m("arg.correct_target"))
    elif action == "metadata-regions":  # EPIC-048 Lote 1
        leaf.add_argument("photo", help=m("arg.mask_photo"))
        leaf.add_argument("--mask", required=True, help=m("arg.metadata_mask"))
        leaf.add_argument("--out", required=True, help=m("arg.regions_out"))
    elif action == "metadata-extract":  # EPIC-048 Lote 2
        leaf.add_argument("regions", help=m("arg.metadata_regions"))
        leaf.add_argument("--out", required=True, help=m("arg.metadata_out"))
        leaf.add_argument(
            "--engine", choices=("tesseract", "none"), default="tesseract", help=m("arg.ocr_engine")
        )
        leaf.add_argument("--languages", default="por+eng", help=m("arg.ocr_languages"))
    elif action == "metadata-capture":  # EPIC-048 Lote 3
        leaf.add_argument("metadata", help=m("arg.metadata_file"))
        leaf.add_argument("--out", required=True, help=m("arg.capture_out"))
        leaf.add_argument("--scan-dpi", type=float, default=None, help=m("arg.scan_dpi"))
    elif action == "metadata-review":  # EPIC-048 Lote 2
        leaf.add_argument("metadata", help=m("arg.metadata_file"))
        leaf.add_argument("--review", required=True, help=m("arg.metadata_review"))
        leaf.add_argument("--out", required=True, help=m("arg.metadata_out"))
    elif action == "artifactset-verify":  # EPIC-046 Lote 1
        leaf.add_argument("folder", help=m("arg.artifactset_folder"))
    elif action == "artifactset-publish":  # EPIC-046 Lote 2
        leaf.add_argument("source", help=m("arg.artifactset_source"))
        leaf.add_argument("--request", required=True, help=m("arg.artifactset_request"))
        leaf.add_argument("--root", required=True, help=m("arg.artifactset_root"))
    elif action == "artifactset-recover":
        leaf.add_argument("root", help=m("arg.artifactset_root"))


def _sweep_arguments(leaf: argparse.ArgumentParser, m: Messages) -> None:
    leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
    leaf.add_argument("--profile", required=True, help=m("arg.sweep_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.sweep_out"))
    leaf.add_argument("--grid", action="append", help=m("arg.sweep_grid"))
    leaf.add_argument("--root", help=m("arg.corpus_root"))
    leaf.add_argument("--pair", action="append", help=m("arg.georef_pair"))
    leaf.add_argument("--search", help=m("arg.georef_search"))
    leaf.add_argument("--masks", help=m("arg.georef_masks"))
    leaf.add_argument("--modelpack", help=m("arg.modelpack_manifest"))
    leaf.add_argument("--pack-dir", help=m("arg.modelpack_dir"))
    leaf.add_argument("--registry", help=m("arg.matcher_registry"))
    leaf.add_argument("--keypoints", type=int, default=4096, help=m("arg.max_keypoints"))
    leaf.add_argument("--threads", type=int, default=1, help=m("arg.runner_threads"))


def ai_arguments(action: str, leaf: argparse.ArgumentParser, m: Messages) -> None:
    """The ModelPack commands and the escalation to the AI matcher (EPIC-050), and the
    probe of the estimator (EPIC-051 Lote 2)."""
    if action == "estimation-probe":
        leaf.add_argument("--golden", help=m("arg.est_golden"))
        leaf.add_argument("--record", help=m("arg.est_record"))
        return
    if action == "georef-estimation-sweep":  # EPIC-051 Lote 3
        _sweep_arguments(leaf, m)
        return
    if action == "georef-escalate":  # Lote 3
        leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
        leaf.add_argument("--classic", required=True, help=m("arg.esc_classic"))
        leaf.add_argument("--verdicts", required=True, help=m("arg.esc_verdicts"))
        leaf.add_argument("--profile", required=True, help=m("arg.esc_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.esc_out"))
        leaf.add_argument("--modelpack", required=True, help=m("arg.modelpack_manifest"))
        leaf.add_argument("--pack-dir", required=True, help=m("arg.modelpack_dir"))
        leaf.add_argument("--registry", required=True, help=m("arg.matcher_registry"))
        leaf.add_argument("--root", help=m("arg.corpus_root"))
        leaf.add_argument("--search", help=m("arg.esc_search"))
        leaf.add_argument("--masks", help=m("arg.esc_masks"))
        leaf.add_argument("--max-pairs", type=int, default=100, help=m("arg.esc_max_pairs"))
    else:  # Lotes 1 and 2
        leaf.add_argument("manifest", help=m("arg.modelpack_manifest"))
        leaf.add_argument("--dir", required=True, help=m("arg.modelpack_dir"))
        leaf.add_argument("--registry", required=True, help=m("arg.matcher_registry"))
    if action in ("georef-escalate", "modelpack-probe"):
        leaf.add_argument("--keypoints", type=int, default=4096, help=m("arg.max_keypoints"))
        leaf.add_argument("--threads", type=int, default=1, help=m("arg.runner_threads"))


def ops_arguments(leaf: argparse.ArgumentParser, action: str, m: Messages) -> None:
    """Arguments of the local ops commands, by family."""
    if action.startswith("quality-profile-"):  # EPIC-025 Lotes 2 to 4
        profile_arguments(leaf, action, m)
    elif action == "sgv-calibrate":  # EPIC-025 Lote 4
        calibration_arguments(leaf, m)
    elif action == "georef-provenance":  # EPIC-026 Lote 3
        leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
        leaf.add_argument("--candidates", required=True, help=m("arg.georef_candidates"))
        leaf.add_argument("--verdicts", required=True, help=m("arg.sgv_verdicts"))
        leaf.add_argument("--out", required=True, help=m("arg.prov_out"))
        leaf.add_argument("--project", help=m("arg.prov_project"))
        leaf.add_argument(
            "--retention", choices=("project", "pinned"), help=m("arg.prov_retention")
        )
    elif action == "georef-results":  # EPIC-030 Lote 3
        leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
        leaf.add_argument("--candidates", required=True, help=m("arg.georef_candidates"))
        leaf.add_argument("--verdicts", required=True, help=m("arg.sgv_verdicts"))
        leaf.add_argument("--provenance", required=True, help=m("arg.res_provenance"))
        leaf.add_argument("--out", required=True, help=m("arg.res_out"))
        leaf.add_argument("--root", help=m("arg.corpus_root"))
        leaf.add_argument("--renders", help=m("arg.res_renders"))
    elif action.startswith(("mask-", "artifactset-", "metadata-")):  # EPIC-045, 046, 048
        _mask_arguments(action, leaf, m)
    elif action.startswith(("modelpack-", "georef-es", "estimation-")):  # EPIC-050, 051
        ai_arguments(action, leaf, m)
    elif action == "output-grid":  # EPIC-044 Lote 1
        leaf.add_argument("candidate", help=m("arg.out_candidate"))
        leaf.add_argument("--output-profile", required=True, help=m("arg.out_profile"))
        leaf.add_argument("--capture", help=m("arg.out_capture"))
    elif action in ("georef-render", "cog-validate", "georef-render-demo"):  # EPIC-044
        render_arguments(leaf, action, m)
    elif action.startswith(("source-", *ORTHO_FAMILIES)):
        source_arguments(leaf, action, m)
    elif action.startswith("plan-"):  # EPIC-029 Lotes 2 and 3, EPIC-065 Lote 2
        plan_arguments(leaf, action, m)
    elif action.startswith("server-"):  # EPIC-113
        server_arguments(leaf, action, m)
    elif action == "provenance-check":  # EPIC-026 Lote 2
        leaf.add_argument("folder", help=m("arg.prov_folder"))
        leaf.add_argument("--assets", help=m("arg.prov_assets"))
    else:
        corpus_arguments(leaf, action, m)


def render_arguments(leaf: argparse.ArgumentParser, action: str, m: Messages) -> None:
    """Arguments of the output commands of EPIC-044 Lote 2."""
    if action == "cog-validate":
        leaf.add_argument("file", help=m("arg.cog_file"))
        leaf.add_argument("--output-profile", required=True, help=m("arg.out_profile"))
        leaf.add_argument("--grid", help=m("arg.cog_grid"))
        leaf.add_argument(
            "--kind", default="technical", choices=("technical", "delivery"), help=m("arg.cog_kind")
        )
        leaf.add_argument("--validity", help=m("arg.cog_validity"))
        return
    leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
    if action == "georef-render":
        leaf.add_argument("--candidates", required=True, help=m("arg.georef_candidates"))
        leaf.add_argument("--verdicts", required=True, help=m("arg.sgv_verdicts"))
        leaf.add_argument("--project", help=m("arg.render_project"))  # EPIC-111 Lote 4
        leaf.add_argument("--graph", help=m("arg.render_graph"))  # EPIC-053 Lote 3
        leaf.add_argument("--flat-reviewable", action="store_true", help=m("arg.render_flat"))
    leaf.add_argument("--output-profile", required=True, help=m("arg.out_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.render_out"))
    leaf.add_argument("--root", help=m("arg.corpus_root"))
    leaf.add_argument("--capture", help=m("arg.out_capture"))
    leaf.add_argument("--pair", action="append", help=m("arg.georef_pair"))


def calibration_arguments(leaf: argparse.ArgumentParser, m: Messages) -> None:
    leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
    leaf.add_argument("--candidates", action="append", required=True, help=m("arg.cal_candidates"))
    leaf.add_argument("--verdicts", action="append", required=True, help=m("arg.cal_verdicts"))
    leaf.add_argument("--sgv-profile", required=True, help=m("arg.sgv_profile"))
    leaf.add_argument("--tolerance", type=float, required=True, help=m("arg.cal_tolerance"))
    leaf.add_argument("--budget", type=int, default=0, help=m("arg.cal_budget"))
    leaf.add_argument("--out", required=True, help=m("arg.cal_out"))
    leaf.add_argument("--root", help=m("arg.corpus_root"))


def corpus_arguments(leaf: argparse.ArgumentParser, action: str, m: Messages) -> None:
    """Arguments of the corpus and georeferencing commands (EPIC-021 to EPIC-024)."""
    if action.startswith(("corpus-", "georef-")):  # EPIC-021, EPIC-023
        leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
    if action in (
        "corpus-verify",
        "georef-run",
        "georef-masks",
        "georef-evaluate",
        "georef-search",
        "georef-search-evaluate",
        "georef-verify",
    ):
        leaf.add_argument("--root", help=m("arg.corpus_root"))
    if action == "georef-search-evaluate":  # EPIC-022 Lote 4
        leaf.add_argument("--search", required=True, help=m("arg.search_folder"))
    if action == "georef-search":  # EPIC-022 Lote 3
        leaf.add_argument("--profile", required=True, help=m("arg.search_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.search_out"))
        leaf.add_argument("--sheet", required=True, help=m("arg.search_sheet"))
        leaf.add_argument("--pair", action="append", help=m("arg.georef_pair"))
    if action in ("georef-evaluate", "georef-verify"):  # EPIC-023 Lote 5, EPIC-024 Lote 4
        leaf.add_argument("--candidates", required=True, help=m("arg.georef_candidates"))
    if action == "georef-evaluate":  # EPIC-024 Lote 4
        leaf.add_argument("--verdicts", help=m("arg.sgv_verdicts"))
        leaf.add_argument("--result", help=m("arg.sgv_result"))
        leaf.add_argument("--split", help=m("arg.sgv_split"))
        leaf.add_argument("--project", help=m("arg.eval_project"))  # EPIC-111 Lote 5
        leaf.add_argument("--poses", help=m("arg.eval_poses"))
        leaf.add_argument("--graph", help=m("arg.eval_graph"))  # EPIC-053 Lote 4
    if action == "georef-verify":  # EPIC-024 Lote 4
        leaf.add_argument("--sgv-profile", required=True, help=m("arg.sgv_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.sgv_out"))
        leaf.add_argument("--masks", help=m("arg.sgv_masks"))  # EPIC-050 Lote 4
    if action == "georef-run":  # EPIC-023 Lote 4
        leaf.add_argument("--profile", required=True, help=m("arg.georef_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.georef_out"))
        leaf.add_argument("--pair", action="append", help=m("arg.georef_pair"))
        leaf.add_argument("--search", help=m("arg.georef_search"))
        leaf.add_argument("--masks", help=m("arg.georef_masks"))
    if action == "georef-masks":  # EPIC-045 Lote 2
        leaf.add_argument("--mask-profile", required=True, help=m("arg.mask_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.masks_out"))
        leaf.add_argument("--pair", action="append", help=m("arg.georef_pair"))
    if action == "corpus-baseline":  # EPIC-028 Lote 2
        leaf.add_argument("--sentinels", required=True, help=m("arg.bl_sentinels"))
        leaf.add_argument("--result", action="append", required=True, help=m("arg.bl_result"))
        leaf.add_argument("--id", required=True, help=m("arg.bl_id"))
        leaf.add_argument("--version", required=True, help=m("arg.bl_version"))
        leaf.add_argument("--created", required=True, help=m("arg.bl_created"))
        leaf.add_argument("--out", required=True, help=m("arg.bl_out"))
    if action == "corpus-gate":  # EPIC-021 Lote 4, gate 2.0 in EPIC-028 Lote 3
        leaf.add_argument("--result", action="append", required=True, help=m("arg.corpus_result"))
        leaf.add_argument("--profile", required=True, help=m("arg.corpus_profile"))
        leaf.add_argument("--sentinels", required=True, help=m("arg.gate_sentinels"))
        leaf.add_argument("--baseline", help=m("arg.gate_baseline"))


def profile_arguments(leaf: argparse.ArgumentParser, action: str, m: Messages) -> None:
    """Arguments of the QualityProfile registry commands (EPIC-025)."""
    leaf.add_argument("registry", help=m("arg.qp_registry"))
    if action == "quality-profile-init":
        leaf.add_argument(
            "--kind", required=True, choices=("official", "custom"), help=m("arg.qp_kind")
        )
    if action in ("quality-profile-init", "quality-profile-clone"):
        leaf.add_argument("--id", required=True, help=m("arg.qp_id"))
    if action == "quality-profile-register":
        leaf.add_argument("profile", help=m("arg.qp_profile"))
    if action in ("quality-profile-retire", "quality-profile-show", "quality-profile-promote"):
        leaf.add_argument("ref", help=m("arg.qp_ref"))
    if action not in ("quality-profile-init", "quality-profile-list", "quality-profile-show"):
        leaf.add_argument("--by", required=True, help=m("arg.qp_by"))
        leaf.add_argument("--reason", required=True, help=m("arg.qp_reason"))
    if action not in ("quality-profile-init", "quality-profile-promote"):
        required = action == "quality-profile-clone"
        leaf.add_argument("--official", required=required, help=m("arg.qp_official"))
    if action == "quality-profile-clone":  # EPIC-025 Lote 3
        leaf.add_argument("--from", dest="source", required=True, help=m("arg.qp_from"))
        leaf.add_argument("--version", help=m("arg.qp_version"))
        leaf.add_argument("--set", action="append", help=m("arg.qp_set"))
        leaf.add_argument("--min-inliers", type=int, help=m("arg.qp_min_inliers"))
    if action == "quality-profile-promote":  # EPIC-025 Lote 4
        leaf.add_argument("--report", required=True, help=m("arg.qp_report"))
        leaf.add_argument("--decision", required=True, help=m("arg.qp_decision"))
