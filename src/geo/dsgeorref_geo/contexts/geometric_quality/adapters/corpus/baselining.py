"""`dsgeorref ops corpus-baseline` (EPIC-028 Lote 2, REQ-SRG-001): writes a versioned
baseline once.

Reads the manifest, the sentinel set and one benchmark-result per split, builds the
layered baseline (domain/corpus/baseline.py) and writes it as
`<out>/<baseline_id>-<baseline_version>.json`. The file is created exclusively: a
baseline that already exists is never overwritten, not even with the same content, so a
new measurement is always a new version. The report gives the file's SHA-256, which a
promotion profile pins to name its baseline. Exit 0 written, 3 refused (the version
exists), 1 unusable input.
"""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...domain import corpus

REFUSED, UNUSABLE = 3, 1


def _load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise corpus.CorpusError(f"arquivo ilegível: {path.name}") from error


def baseline_file(manifest: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: sentinels (Path), results (list of Path), baseline_id, baseline_version,
    created and out (folder of the corpus baselines)."""
    identity = {k: str(options[k]) for k in ("baseline_id", "baseline_version", "created")}
    try:
        parsed = corpus.validate(corpus.parse(_load(manifest)))
        sentinels = corpus.parse_sentinels(_load(Path(options["sentinels"])))
        results = [_load(Path(p)) for p in options["results"]]
        document = corpus.baseline(parsed, sentinels, results, identity)
    except (corpus.CorpusError, KeyError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    folder = Path(options["out"])
    target = folder / f"{identity['baseline_id']}-{identity['baseline_version']}.json"
    data = (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        problem = f"o baseline {target.name} já existe e é imutável: publique outra versão"
        return {"ok": False, "problems": [problem]}, REFUSED
    except OSError as error:
        return {"ok": False, "problems": [f"não foi possível gravar: {error.strerror}"]}, UNUSABLE
    sentinel_layer = document["sentinels"]
    return {
        "ok": True,
        "baseline": str(target),
        "sha256": hashlib.sha256(data).hexdigest(),
        "layers": sorted(document["layers"]),
        "sentinels": {k: sentinel_layer[k] for k in ("total", "held", "broken")},
    }, 0
