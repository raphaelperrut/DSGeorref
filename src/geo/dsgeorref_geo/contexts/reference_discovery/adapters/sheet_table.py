"""The MI -> INOM table (EPIC-022 Lote 1): a versioned CSV, checked row by row.

Columns `mi,inom`. Every INOM must compute (sheets.inom_bounds) and every MI appears once;
a bad table is refused whole, never partially loaded.
"""

import csv
from pathlib import Path

from ..domain.search import SearchError, SheetIndex, inom_bounds, normalise


def load_sheet_table(path: Path, source: str) -> SheetIndex:
    table: dict[str, str] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or not {"mi", "inom"} <= set(reader.fieldnames):
            raise SearchError(f"tabela MI-INOM sem colunas mi e inom: {path.name}")
        for line, row in enumerate(reader, start=2):
            mi = (row["mi"] or "").strip().lstrip("0") or "0"
            if not mi.isdigit() and not mi.replace("-", "").isalnum():
                raise SearchError(f"tabela MI-INOM linha {line}: MI inválido")
            inom = normalise(row["inom"] or "")
            inom_bounds(inom)
            if mi in table and table[mi] != inom:
                raise SearchError(f"tabela MI-INOM linha {line}: MI {mi} repetido com outra folha")
            table[mi] = inom
    if not table:
        raise SearchError(f"tabela MI-INOM vazia: {path.name}")
    return SheetIndex(table, source)
