"""Builds `dual_softmax.onnx` (EPIC-101): the arithmetic of `coarse.mutual_best` as a graph, for
the video card. It has no weights, only operations, and is not part of any ModelPack.

    python tools/modelpacks/build_dual_softmax.py OUT.onnx

Needs `onnx`, which the product does not: run it in an environment of its own.
"""

import sys
from pathlib import Path

import onnx
from onnx import TensorProto, helper

OPSET, IR = 17, 8


def graph() -> onnx.ModelProto:
    node = helper.make_node
    nodes = [
        node("Transpose", ["b"], ["bt"], perm=[1, 0]),
        node("MatMul", ["a", "bt"], ["raw"]),
        node("Mul", ["raw", "scale"], ["scores"]),
        node("Softmax", ["scores"], ["rows"], axis=1),
        node("Softmax", ["scores"], ["cols"], axis=0),
        node("Mul", ["rows", "cols"], ["share"]),
        node("ArgMax", ["share"], ["best"], axis=1, keepdims=0),
        node("ReduceMax", ["share"], ["value"], axes=[1], keepdims=0),
        node("ReduceMax", ["share"], ["column"], axes=[0], keepdims=0),
    ]
    floats, wide = TensorProto.FLOAT, TensorProto.INT64
    body = helper.make_graph(
        nodes,
        "dual_softmax",
        [
            helper.make_tensor_value_info("a", floats, ["n", "c"]),
            helper.make_tensor_value_info("b", floats, ["m", "c"]),
            helper.make_tensor_value_info("scale", floats, []),
        ],
        [
            helper.make_tensor_value_info("best", wide, ["n"]),
            helper.make_tensor_value_info("value", floats, ["n"]),
            helper.make_tensor_value_info("column", floats, ["m"]),
        ],
    )
    model = helper.make_model(body, opset_imports=[helper.make_opsetid("", OPSET)])
    model.ir_version = IR
    onnx.checker.check_model(model)
    return model


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(graph().SerializeToString())
