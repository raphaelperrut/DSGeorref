"""The weights of the text reader (EPIC-099 Lote 4): takes the two models named in
`infra/ai/model-packs/pp-ocrv3-onnx-1.0.0.json` out of the package they are published in, checks
the SHA-256 and the size of each, and writes them to a folder outside the repository. The
package is only opened as a zip: nothing in it is installed or run.

    .venv/Scripts/python tools/modelpacks/fetch_text_reader.py --out C:/.../pp-ocrv3-onnx-1.0.0
"""

import argparse
import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "infra/ai/model-packs/pp-ocrv3-onnx-1.0.0.json"
HOST = "https://files.pythonhosted.org/"
LIMIT = 64 << 20


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path)
    out = parser.parse_args().out
    if ROOT in out.resolve().parents:
        print("--out precisa ficar fora do repositório", file=sys.stderr)
        return 1
    files = json.loads(PACK.read_text(encoding="utf-8"))["files"]
    if any(not f["url"].startswith(HOST) for f in files):
        return 1
    with urllib.request.urlopen(files[0]["url"], timeout=60) as answer:  # nosec B310
        package = zipfile.ZipFile(io.BytesIO(answer.read(LIMIT)))
    for item in files:
        data = package.read(f"rapidocr_onnxruntime/models/{item['name']}")
        if len(data) != item["bytes"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
            print(f"{item['name']}: SHA-256 diferente do manifesto; nada gravado", file=sys.stderr)
            return 1
    out.mkdir(parents=True, exist_ok=True)
    for item in files:
        (out / item["name"]).write_bytes(
            package.read(f"rapidocr_onnxruntime/models/{item['name']}")
        )
    print(f"{len(files)} arquivos conferidos em {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
