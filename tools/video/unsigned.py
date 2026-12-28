"""The same int8 model with its weights stored unsigned: python unsigned.py <in.onnx> <out.onnx>

On processors without VNNI (part of GitHub's machines), onnxruntime multiplies unsigned inputs
with signed weights in 16-bit sums that overflow. Whisper then heard "customer customer
customer ..." where another machine heard the whole line, and a film's lines were cut in the
wrong places (28 Dec 2026). Unsigned weights take the way that cannot overflow. Every weight w
becomes w + 128 and its zero point z becomes z + 128, so each product stays exactly the same:
https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html
"""

import sys

import numpy as np
import onnx
from onnx import numpy_helper


def unsigned(model: onnx.ModelProto) -> int:
    """Turns the weights of every whole-number matrix product; returns how many there were."""
    held = {t.name: t for t in model.graph.initializer}
    turned: set[str] = set()
    for node in model.graph.node:
        if node.op_type != "MatMulInteger":
            continue
        for name in (node.input[1], node.input[3]):  # the weights and their zero point
            if name in turned:
                continue
            t = held[name]
            if t.data_type != onnx.TensorProto.INT8:
                raise SystemExit(f"{name} is not int8")
            t.CopyFrom(
                numpy_helper.from_array(
                    (numpy_helper.to_array(t).astype(np.int16) + 128).astype(np.uint8), name
                )
            )
            turned.add(name)
    return len(turned)


if __name__ == "__main__":
    model = onnx.load(sys.argv[1])
    if not unsigned(model):
        raise SystemExit(f"{sys.argv[1]} has no int8 weights to turn")
    onnx.save(model, sys.argv[2])
