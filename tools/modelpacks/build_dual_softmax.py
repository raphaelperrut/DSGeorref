"""Builds `dual_softmax_total.onnx` and `dual_softmax_share.onnx` (EPIC-101): the arithmetic of
`coarse.mutual_best` as graphs, for the video card. They have no weights, only operations, and
are not part of any ModelPack.

    python tools/modelpacks/build_dual_softmax.py OUT_FOLDER

A block of rows of the scores at a time, always of the same size, so that the card needs little
memory and always the same: the first graph gives each column's part of its total, the second,
with the totals, the best share of each row and of each column. `rows` and `cols` are 0 for a
real token and very negative for one that only fills the block.

Needs `onnx`, which the product does not: run it in an environment of its own.
"""

import sys
from pathlib import Path

import onnx
from onnx import TensorProto, helper

OPSET, IR = 17, 8
FLOAT, WIDE = TensorProto.FLOAT, TensorProto.INT64
node = helper.make_node


def _log_total(scores: str, axis: int, out: str) -> list[onnx.NodeProto]:
    """log(sum(exp(scores))) along an axis, without overflow."""
    return [
        node("ReduceMax", [scores], [f"{out}_top"], axes=[axis], keepdims=1),
        node("Sub", [scores, f"{out}_top"], [f"{out}_down"]),
        node("Exp", [f"{out}_down"], [f"{out}_exp"]),
        node("ReduceSum", [f"{out}_exp", f"{out}_axis"], [f"{out}_sum"], keepdims=1),
        node("Log", [f"{out}_sum"], [f"{out}_log"]),
        node("Add", [f"{out}_log", f"{out}_top"], [out]),
    ]


def _axis(axis: int, out: str) -> onnx.TensorProto:
    return helper.make_tensor(f"{out}_axis", WIDE, [1], [axis])


SCORES = [
    node("Transpose", ["b"], ["bt"], perm=[1, 0]),
    node("MatMul", ["a", "bt"], ["raw"]),
    node("Mul", ["raw", "scale"], ["scaled"]),
    node("Add", ["scaled", "rows"], ["by_rows"]),
    node("Add", ["by_rows", "cols"], ["scores"]),
]
INPUTS = [
    ("a", ["n", "c"]),
    ("b", ["m", "c"]),
    ("scale", []),
    ("rows", ["n", 1]),
    ("cols", [1, "m"]),
]


def _model(name, nodes, inputs, outputs, constants) -> onnx.ModelProto:
    body = helper.make_graph(
        nodes,
        name,
        [helper.make_tensor_value_info(n, FLOAT, shape) for n, shape in inputs],
        [helper.make_tensor_value_info(n, kind, shape) for n, kind, shape in outputs],
        constants,
    )
    model = helper.make_model(body, opset_imports=[helper.make_opsetid("", OPSET)])
    model.ir_version = IR
    onnx.checker.check_model(model)
    return model


def models() -> dict[str, onnx.ModelProto]:
    share = [
        *_log_total("scores", 1, "of_row"),
        node("Add", ["scores", "scores"], ["twice"]),
        node("Sub", ["twice", "of_row"], ["less_row"]),
        node("Sub", ["less_row", "total"], ["logs"]),
        node("Exp", ["logs"], ["share"]),
        node("ArgMax", ["share"], ["best"], axis=1, keepdims=0),
        node("ReduceMax", ["share"], ["value"], axes=[1], keepdims=0),
        node("ReduceMax", ["share"], ["column"], axes=[0], keepdims=0),
    ]
    return {
        "dual_softmax_total": _model(
            "dual_softmax_total",
            [*SCORES, *_log_total("scores", 0, "part")],
            INPUTS,
            [("part", FLOAT, [1, "m"])],
            [_axis(0, "part")],
        ),
        "dual_softmax_share": _model(
            "dual_softmax_share",
            [*SCORES, *share],
            [*INPUTS, ("total", [1, "m"])],
            [("best", WIDE, ["n"]), ("value", FLOAT, ["n"]), ("column", FLOAT, ["m"])],
            [_axis(1, "of_row")],
        ),
    }


if __name__ == "__main__":
    for name, model in models().items():
        (Path(sys.argv[1]) / f"{name}.onnx").write_bytes(model.SerializeToString())
