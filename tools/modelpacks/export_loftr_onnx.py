"""Turns the authors' LoFTR outdoor weights into the ONNX files of the `loftr-outdoor-onnx`
ModelPack (EPIC-112 Lote 1, ADR-074). A maintenance tool, run by hand and once per pack
version: the product never imports torch, and nothing here runs in the CI.

    python tools/modelpacks/export_loftr_onnx.py loftr_outdoor.ckpt FOLDER

It needs torch, kornia, onnx, onnxscript and onnxruntime in an environment of its own (the
versions used are in infra/ai/README.md). The checkpoint is checked against the SHA-256 of
the published file before it is opened.

LoFTR is cut in three, so that nothing with a data-dependent shape goes into ONNX:
- loftr_features.onnx: one image (1, 1, H, W) in [0, 1], H and W multiples of 8 -> its
  coarse map (1/8, position encoded) and its fine map (1/2);
- loftr_coarse.onnx: the two coarse maps -> the tokens of both, after the transformer;
- loftr_fine.onnx: the 5 x 5 fine windows and the coarse tokens of each match -> the offset
  of the match in the second image, in [-1, 1] of half a window.
The dual softmax and the choice of the matches stay in the runner (adapters/onnx/loftr.py).
"""

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

WEIGHTS_SHA256 = "21f5bec5968178e8bc8b7633441836fe5de4f47d861dd2cd7dc38e271b0479ec"
OPSET = 17
MAX_CELLS = 128  # position encoding for images up to 1024 px (the runner takes up to 832)


def _modules(checkpoint: Path) -> dict[str, tuple[Any, tuple[Any, ...], list[str], list[str], Any]]:
    import torch
    from kornia.feature import LoFTR

    whole = LoFTR(pretrained=None)
    whole.load_state_dict(
        torch.load(checkpoint, map_location="cpu", weights_only=True)["state_dict"]
    )
    whole.pos_encoding.update_position_encoding_size((MAX_CELLS, MAX_CELLS))
    whole.eval()

    class Features(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.backbone, self.encoding = whole.backbone, whole.pos_encoding

        def forward(self, image: Any) -> Any:
            coarse, fine = self.backbone(image)
            return self.encoding(coarse), fine

    class Coarse(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.transformer = whole.loftr_coarse

        def forward(self, coarse0: Any, coarse1: Any) -> Any:
            a, b = (c.flatten(2).transpose(1, 2) for c in (coarse0, coarse1))
            return self.transformer(a, b, None, None)

    class Fine(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.pre, self.transformer = whole.fine_preprocess, whole.loftr_fine
            steps = torch.linspace(-1, 1, 5)
            grid = torch.stack(torch.meshgrid(steps, steps, indexing="xy"), -1).reshape(1, 25, 2)
            self.register_buffer("grid", grid)

        def forward(self, windows0: Any, windows1: Any, tokens0: Any, tokens1: Any) -> Any:
            def merged(windows: Any, tokens: Any) -> Any:
                context = self.pre.down_proj(tokens).unsqueeze(1).expand(-1, 25, -1)
                return self.pre.merge_feat(torch.cat([windows, context], -1))

            a, b = self.transformer(merged(windows0, tokens0), merged(windows1, tokens1))
            heat = torch.softmax((b @ a[:, 12, :, None])[..., 0] / a.shape[-1] ** 0.5, 1)
            return (heat[..., None] * self.grid).sum(1)

    image = torch.rand(1, 1, 96, 128)
    with torch.no_grad():
        coarse, fine = Features()(image)
    other = torch.rand(1, 256, 10, 14)
    windows, tokens = torch.rand(3, 25, fine.shape[1]), torch.rand(3, 256)
    size = {2: "rows", 3: "cols"}
    count = {0: "matches"}
    return {
        "loftr_features.onnx": (
            Features(), (image,), ["image"], ["coarse", "fine"],
            {"image": size, "coarse": {2: "r8", 3: "c8"}, "fine": {2: "r2", 3: "c2"}},
        ),
        "loftr_coarse.onnx": (
            Coarse(), (coarse, other), ["coarse0", "coarse1"], ["tokens0", "tokens1"],
            {
                "coarse0": {2: "r0", 3: "c0"}, "coarse1": {2: "r1", 3: "c1"},
                "tokens0": {1: "n0"}, "tokens1": {1: "n1"},
            },
        ),
        "loftr_fine.onnx": (
            Fine(), (windows, windows, tokens, tokens),
            ["windows0", "windows1", "tokens0", "tokens1"], ["offset"],
            dict.fromkeys(("windows0", "windows1", "tokens0", "tokens1", "offset"), count),
        ),
    }  # fmt: skip


def export(checkpoint: Path, folder: Path) -> list[dict[str, Any]]:
    import torch

    if hashlib.sha256(checkpoint.read_bytes()).hexdigest() != WEIGHTS_SHA256:
        raise SystemExit("o checkpoint não é o loftr_outdoor.ckpt publicado (SHA-256 diferente)")
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, (module, example, inputs, outputs, axes) in _modules(checkpoint).items():
        path = folder / name
        torch.onnx.export(
            module.eval(), example, str(path), input_names=inputs, output_names=outputs,
            dynamic_axes=axes, opset_version=OPSET, dynamo=False,
        )  # fmt: skip
        data = path.read_bytes()
        rows.append({"name": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
    return rows


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("uso: export_loftr_onnx.py loftr_outdoor.ckpt PASTA")
    print(json.dumps(export(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
