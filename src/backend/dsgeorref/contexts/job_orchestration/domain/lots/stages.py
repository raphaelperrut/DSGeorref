"""Where a running lot is, read from what the scripts of infra/lots say (ADR-081).

The scripts are not rewritten: each stage begins at a line they already print. A lot only goes
forward; a line of an earlier stage, said again later, changes nothing.
"""

import re
from dataclasses import dataclass, replace

MOSAIC, SEARCH, IMAGERY = "mosaic", "search", "imagery"
MATCHING, NEIGHBOURS, OUTPUT = "matching", "neighbours", "output"
STAGES = (MOSAIC, SEARCH, IMAGERY, MATCHING, NEIGHBOURS, OUTPUT)
# The beginning of the line that opens each stage; the contract test finds each in its script.
OPENS = (
    ("=== 1 de 2", MOSAIC),
    ("== reference-triage ", SEARCH),
    ("== lot-references ", IMAGERY),
    ("== lot-manifest ", MATCHING),
    ("=== revisáveis de terreno plano", NEIGHBOURS),
    ("=== o mosaico ajustado", NEIGHBOURS),
    ("=== vizinhas como referência", NEIGHBOURS),
    ("=== pasta de saída", OUTPUT),
)
ROUND = re.compile(r"-- rodada (\d+)")
COUNT = re.compile(r"(triagem|sobreposições)\b(.*): (\d+)/(\d+) (?:folhas|pares)")
# A search that begins, and one that only looks again where another already found something.
BEGINS = re.compile(r"-- .*(?:no Brasil inteiro|em volta da região informada)")
AGAIN = re.compile(r"-- .*(?:confirma no lugar previsto|em volta do que já foi achado)")
PERCENT = re.compile(r".*\((\d{1,3})%\) · ")
STEP = re.compile(r"=?== ([a-z][a-z-]+) ")
# How a lot stops, by the words of the scripts; anything else is told as it was said.
FAILURES = (
    ("o lote não cabe", "does_not_fit"),
    ("a busca não achou o lugar", "place_not_found"),
    ("nenhuma CBERS da área", "imagery_unavailable"),
    ("a placa de vídeo não passou", "graphics_card"),
    ("a busca precisa de duas fotos", "few_photos"),
    ("não encontrado:", "missing_file"),
)
STOPPED = "stopped"
MAX_TOLD = 500


@dataclass(frozen=True)
class Progress:
    stage: str | None = None
    done: int | None = None  # of `total`, inside the stage: sheets, pairs or percent
    total: int | None = None
    round: int | None = None
    checking: bool | None = None  # every sheet was seen: now, again, only the best ones
    counting: str | None = None  # the matcher that counts sheets

    def after(self, line: str) -> "Progress":
        line = line.strip()
        for opening, stage in OPENS:
            if line.startswith(opening):
                return self._open(stage)
        if match := ROUND.fullmatch(line):
            return replace(self, done=None, total=None, round=int(match[1]))
        if BEGINS.match(line) or AGAIN.match(line):
            checking = True if AGAIN.match(line) else None
            return replace(self, done=None, total=None, checking=checking, counting=None)
        if match := COUNT.fullmatch(line):
            # in one search, the second matcher sees only the best sheets of the first
            second = match[1] == "triagem" and self.counting not in (None, match[2])
            return replace(self, done=int(match[3]), total=int(match[4]), counting=match[2],
                           checking=True if second else self.checking)  # fmt: skip
        if match := PERCENT.match(line):
            return replace(self, done=min(int(match[1]), 100), total=100)
        if STEP.match(line):  # another command: the count of the one before is over
            return replace(self, done=None, total=None)
        return self

    def _open(self, stage: str) -> "Progress":
        before = STAGES.index(self.stage) if self.stage else -1
        if STAGES.index(stage) <= before:
            return replace(self, done=None, total=None)
        return Progress(stage)


def failure(told: str) -> tuple[str, str]:
    """The code of a stop and what was said, on one line and not too long."""
    text = " ".join(told.split())[:MAX_TOLD]
    code = next((code for words, code in FAILURES if words in text), STOPPED)
    return code, text
