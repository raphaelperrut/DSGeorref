"""The next step of a photo the lot could not use (ADR-067 D4, EPIC-057).

Each reason leads to one or more actions of a versioned catalog; an action has a description
and, when there is one, the command, with the photos (their attempts, the corpus pairs) filled
in and the folders as placeholders (`<GRAFO>`, `<CANDIDATOS>`...) that `ops lot-results`
replaces. A reason the catalog does not know leads to `inspect`. A photo the SGV sent to review
also gets `review_and_approve`, even when the graph could not recover it.
"""

from collections.abc import Sequence

STEPS_VERSION = "1.0.0"
RUN = "ops reference-graph <ARGUMENTOS_DA_RODADA> --previous <GRAFO>"

# action: (description, command template or None). {approve}: one --approve per photo;
# {photos}: the photos separated by spaces; {pairs}: one --pair per photo.
ACTIONS: dict[str, tuple[str, str | None]] = {
    "review_and_approve": (
        "revisar a foto que o SGV mandou para revisão e, se estiver boa, aprová-la como referência",
        f"{RUN} {{approve}} --by <QUEM> --reason <MOTIVO> --out <NOVO_GRAFO>",
    ),
    "approve_neighbour": (
        "aprovar como referência uma vizinha revisável, para dar à foto uma seed",
        f"{RUN} --approve <VIZINHA_REVISAVEL> --by <QUEM> --reason <MOTIVO> --out <NOVO_GRAFO>",
    ),
    "mosaic": (
        "tentar o mosaico das vizinhas, como último recurso, com dois saltos",
        f"{RUN} --photos {{photos}} --max-depth 2 --mosaic --out <NOVO_GRAFO>",
    ),
    "widen": (
        "ampliar o orçamento: há vizinhas que não foram examinadas",
        f"{RUN} --widen --attempts-per-photo <N> --out <NOVO_GRAFO>",
    ),
    "redo": (
        "refazer a foto: algo de que ela dependia mudou ou não confere",
        f"{RUN} --photos {{photos}} --out <NOVO_GRAFO>",
    ),
    "review_alternatives": (
        "revisar as tentativas que se contradizem e escolher uma, ou nenhuma",
        "ops reference-graph-sensitivity <GRAFO> --candidates <CANDIDATOS> "
        "--verdicts <VEREDITOS> --profile <PERFIL_SENSIBILIDADE>",
    ),
    "fit_camera": (
        "ajustar a câmera: sem pose plausível a foto não vira ortofoto",
        "ops camera-fit <CANDIDATOS> --project <PROJETO>",
    ),
    "marginal_metadata": (
        "ler os metadados marginais (EPIC-048) para situar a foto",
        "ops metadata-extract <ARGUMENTOS_DOS_METADADOS>",
    ),
    "correct_components": (
        "corrigir os componentes provisórios: ligar a foto às suas vizinhas",
        "ops provisional-components-correct <COMPONENTES> --correct <CORRECOES> --out <NOVOS>",
    ),
    "alternative_source": (
        "buscar outra referência (SPOT, Landsat; EPIC-059)",
        None,
    ),
    "rerun": (
        "rodar de novo o georreferenciamento direto das fotos",
        "ops georef-run <MANIFESTO> --profile <PERFIL> --out <NOVA_RODADA> {pairs}",
    ),
    "restore_input": (
        "devolver a imagem registrada: o arquivo sumiu ou mudou desde o registro",
        None,
    ),
    "inspect": (
        "examinar o caso: o motivo não tem próximo passo no catálogo",
        None,
    ),
}

# reason (exact or prefix before ":"): actions, in the order to try them
BY_REASON: dict[str, tuple[str, ...]] = {
    "sgv_reviewable": ("review_and_approve",),
    "sgv_rejected": ("alternative_source",),
    "no_candidate": ("marginal_metadata", "correct_components"),
    "no_seed_neighbour": ("approve_neighbour", "alternative_source"),
    "all_neighbours_refused": ("mosaic", "approve_neighbour", "alternative_source"),
    "budget_exhausted": ("widen",),
    "invalidated": ("redo",),
    "depends_on_invalidated": ("redo",),
    "seed_lost": ("redo",),
    "candidate_changed": ("redo",),
    "verdict_changed": ("redo",),
    "pose_changed": ("redo",),
    "evidence_mismatch": ("redo",),
    "inconsistent_alternatives": ("review_alternatives",),
    "not_orthophoto": ("fit_camera",),
    "failed": ("rerun",),
    "cancelled": ("rerun",),
}
FAILED_INPUT = "failed:input.unavailable"


def actions(reason: str, reviewable: bool) -> tuple[str, ...]:
    """The actions for a reason, `review_and_approve` first when the SGV sent the photo to
    review."""
    if reason == FAILED_INPUT:
        found: tuple[str, ...] = ("restore_input",)
    else:
        found = BY_REASON.get(reason) or BY_REASON.get(reason.split(":", 1)[0]) or ("inspect",)
    if reviewable and "review_and_approve" not in found:
        found = ("review_and_approve", *found)
    return found


def command(action: str, attempts: Sequence[str]) -> str | None:
    """The command of an action for these photos (their attempts), or None."""
    template = ACTIONS[action][1]
    if template is None:
        return None
    return template.format(
        approve=" ".join(f"--approve {a}" for a in attempts),
        photos=" ".join(attempts),
        pairs=" ".join(f"--pair {a}" for a in attempts),
    )
