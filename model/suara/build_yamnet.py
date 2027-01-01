"""Ubah bobot YAMNet (AudioSet, Apache-2.0) menjadi ONNX untuk deteksi teriakan. Tidak ada training.

    pip install h5py onnx numpy
    curl -O https://storage.googleapis.com/audioset/yamnet.h5
    python build_yamnet.py yamnet.h5 yamnet.onnx

Masukan `mel` [N, 96, 64] dari sbc/guardian/audio/mel.py, keluaran `scores` [N, 521] (0..1 per kelas).
Batch-norm digabung ke konvolusi, dan bobot disimpan float16 supaya berkasnya separuh.
"""
import sys

import h5py
import numpy as np
import onnx
from onnx import TensorProto as T, helper as H, numpy_helper as N

STRIDES = [2, 1, 2, 1, 2, 1, 2, 1, 1, 1, 1, 1, 2, 1]    # lapis 1..14


def main(src, dst):
    f = h5py.File(src, "r")
    nodes, inits = [H.make_node("Unsqueeze", ["mel", "axis"], ["x0"])], [N.from_array(np.array([1]), "axis")]
    size = (96, 64)

    def get(name, leaf):
        return np.array(f[name][name][leaf])

    def const(name, arr):
        inits.append(N.from_array(arr.astype(np.float16), name + "_h"))
        nodes.append(H.make_node("Cast", [name + "_h"], [name], to=T.FLOAT))

    def conv(name, kernel, x, stride, group=1):
        nonlocal size
        scale = 1 / np.sqrt(get(name + "/bn", "moving_variance:0") + 1e-4)
        w = kernel.transpose(3, 2, 0, 1) * scale[:, None, None, None]
        const(name + "_w", w)
        const(name + "_b", get(name + "/bn", "beta:0") - get(name + "/bn", "moving_mean:0") * scale)
        k, pads = w.shape[2], []
        for s in size:                                  # padding SAME ala TensorFlow (bisa tidak simetris)
            total = max((-(-s // stride) - 1) * stride + k - s, 0)
            pads.append((total // 2, total - total // 2))
        size = tuple(-(-s // stride) for s in size)
        nodes.append(H.make_node("Conv", [x, name + "_w", name + "_b"], [name + "_c"], strides=[stride] * 2, group=group,
                                 kernel_shape=[k, k], pads=[pads[0][0], pads[1][0], pads[0][1], pads[1][1]]))
        nodes.append(H.make_node("Relu", [name + "_c"], [name + "_r"]))
        return name + "_r"

    x = conv("layer1/conv", get("layer1/conv", "kernel:0"), "x0", STRIDES[0])
    for i, stride in enumerate(STRIDES[1:], 2):
        d = get(f"layer{i}/depthwise_conv", "depthwise_kernel:0").transpose(0, 1, 3, 2)     # [h, w, 1, c]
        x = conv(f"layer{i}/depthwise_conv", d, x, stride, group=d.shape[3])
        x = conv(f"layer{i}/pointwise_conv", get(f"layer{i}/pointwise_conv", "kernel:0"), x, 1)
    const("fc_w", get("logits", "kernel:0"))
    const("fc_b", get("logits", "bias:0"))
    nodes += [H.make_node("GlobalAveragePool", [x], ["gap"]), H.make_node("Flatten", ["gap"], ["emb"]),
              H.make_node("Gemm", ["emb", "fc_w", "fc_b"], ["logit"]), H.make_node("Sigmoid", ["logit"], ["scores"])]
    g = H.make_graph(nodes, "yamnet", [H.make_tensor_value_info("mel", T.FLOAT, ["n", 96, 64])],
                     [H.make_tensor_value_info("scores", T.FLOAT, ["n", 521])], inits)
    m = H.make_model(g, opset_imports=[H.make_opsetid("", 13)], producer_name="guideo")
    m.ir_version = 8
    onnx.checker.check_model(m)
    onnx.save(m, dst)
    print(f"{dst}: {len(m.SerializeToString()) / 1e6:.1f} MB")


if __name__ == "__main__":
    main(*sys.argv[1:3])
