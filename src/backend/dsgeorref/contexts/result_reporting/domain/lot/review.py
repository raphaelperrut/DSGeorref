"""What people decided about the photos of a lot, in its output folder (EPIC-035, ADR-086).

`revisao.json` is `lot-review` 1.0.0: the last decision on each photo, who made it and when. The
verdict of the verifier does not change with it: a refused photo leaves the georeferenced ones
for a folder of its own, and an approved one stays where it is.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

VERSION = "1.0.0"
REVIEW, REFUSED = "revisao.json", "recusadas"
DECISIONS = {"approved": "Aprovada", "refused": "Recusada"}


@dataclass(frozen=True)
class Review:
    decisions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # by photo

    @classmethod
    def parse(cls, document: Any, reviewable: set[str]) -> "Review":
        """`reviewable`: the photos the verifier left for a person; nobody decides on others."""
        if not isinstance(document, Mapping) or document.get("schema_version") != VERSION:
            raise ValueError("revisao.json de outra versão")
        decisions = document["photos"]
        if not set(decisions) <= reviewable:
            wrong = ", ".join(sorted(set(decisions) - reviewable))
            raise ValueError(f"foto que o verificador não deixou para revisão: {wrong}")
        if any(d["decision"] not in DECISIONS for d in decisions.values()):
            raise ValueError("decisão desconhecida em revisao.json")
        return cls(decisions)

    def refused(self, name: str) -> bool:
        return self.of(name) == "refused"

    def of(self, name: str) -> str | None:
        found = self.decisions.get(name)
        return None if found is None else str(found["decision"])

    def said(self, name: str) -> str | None:
        """As people read it: Aprovada por Raphael em 27/12/2026 14:30."""
        found = self.decisions.get(name)
        if found is None:
            return None
        when = datetime.fromisoformat(found["at"]).astimezone().strftime("%d/%m/%Y %H:%M")
        return f"{DECISIONS[found['decision']]} por {found['by']} em {when}"

    def lines(self) -> str:
        """For the end of the LEIA-ME.txt, which was written before anyone looked."""
        if not self.decisions:
            return ""
        rows = [f"- {name}: {self.said(name)}." for name in sorted(self.decisions)]
        told = (
            "REVISÃO POR UMA PESSOA",
            "",
            "Fotos que o SGV deixou para uma pessoa olhar. O que está escrito acima é de antes da",
            "revisão. As recusadas estão na pasta recusadas, fora das georreferenciadas.",
            "",
            *rows,
        )
        return "\r\n\r\n" + "\r\n".join(told) + "\r\n"
