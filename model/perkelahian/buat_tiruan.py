"""Model TIRUAN untuk test dan simulator: bentuknya sesuai KONTRAK.md, isinya hanya "gambar merah = perkelahian".

    pip install onnx numpy
    python buat_tiruan.py                       # -> work/tiruan.onnx

Ingatannya rata-rata bergerak: ingatan = 0,5 x ingatan + 0,5 x kemerahan. Merah terus 2-3 gambar -> prob mendekati 1.
"""
import sys
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto as T, helper as H, numpy_helper as N


def main(dst=Path(__file__).parent / "work" / "tiruan.onnx"):
    weight = np.array([1, -0.5, -0.5], np.float32).reshape(1, 3, 1, 1)      # kemerahan = R - (G + B) / 2
    nodes = [H.make_node("GlobalAveragePool", ["image"], ["rgb"]), H.make_node("Conv", ["rgb", "weight"], ["red4"]),
             H.make_node("Flatten", ["red4"], ["red"]), H.make_node("Add", ["red", "in_rata"], ["sum"]),
             H.make_node("Mul", ["sum", "half"], ["out_rata"]), H.make_node("Sub", ["out_rata", "limit"], ["over"]),
             H.make_node("Mul", ["over", "gain"], ["logit"]), H.make_node("Sigmoid", ["logit"], ["prob"])]
    inits = [N.from_array(weight, "weight")] + [N.from_array(np.float32(v), k)
                                                for k, v in (("half", 0.5), ("limit", 0.3), ("gain", 20))]
    vi = H.make_tensor_value_info
    graph = H.make_graph(nodes, "tiruan", [vi("image", T.FLOAT, [1, 3, 172, 172]), vi("in_rata", T.FLOAT, [1, 1])],
                         [vi("prob", T.FLOAT, [1, 1]), vi("out_rata", T.FLOAT, [1, 1])], inits)
    model = H.make_model(graph, opset_imports=[H.make_opsetid("", 13)], producer_name="guideo")
    model.ir_version = 8
    onnx.checker.check_model(model)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    onnx.save(model, str(dst))
    print(dst)


if __name__ == "__main__":
    main(*sys.argv[1:2])
