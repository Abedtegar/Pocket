"""Ubah ukuran input model YOLOv5 ONNX (ekspor Ultralytics, statis) tanpa training dan tanpa PyTorch.

Bobot tidak berubah; hanya ukuran input dan tabel grid/anchor yang dipotong. Contoh 320x320 -> 320x256:
    pip install onnx
    python tools/make_rect_model.py ../model/hasil_v6/yolov5n_gunting_pisau_v6.onnx \
        ../model/hasil_v6/yolov5n_gunting_pisau_v6_320x256.onnx --height 256
Ukuran baru harus kelipatan 32 dan tidak lebih besar dari ukuran asli.
"""
from __future__ import annotations

import argparse

import onnx
from onnx import numpy_helper as nh


def convert(model: onnx.ModelProto, height: int, width: int) -> onnx.ModelProto:
    g = model.graph
    dims = g.input[0].type.tensor_type.shape.dim
    h0, w0 = dims[2].dim_value, dims[3].dim_value
    if height % 32 or width % 32 or not 0 < height <= h0 or not 0 < width <= w0:
        raise ValueError(f"ukuran harus kelipatan 32 dan <= {w0}x{h0}")
    dims[2].dim_value, dims[3].dim_value = height, width
    grids = {(h0 // s, w0 // s): (height // s, width // s) for s in (8, 16, 32)}
    rows = {3 * a * b: 3 * c * d for (a, b), (c, d) in grids.items()}
    changed = 0
    for init in g.initializer:
        a = nh.to_array(init)
        if a.ndim == 5 and a.shape[2:4] in grids:                       # tabel grid/anchor [1,3,ny,nx,2]
            ny, nx = grids[a.shape[2:4]]
            a = a[:, :, :ny, :nx].copy()
        elif a.ndim == 1 and a.size == 5 and tuple(a[3:]) in grids:     # reshape [1,3,no,ny,nx]
            a = a.copy()
            a[3:] = grids[tuple(a[3:])]
        elif a.ndim == 1 and a.size == 3 and a[0] == 1 and int(a[1]) in rows:  # reshape [1,N,no]
            a = a.copy()
            a[1] = rows[int(a[1])]
        else:
            continue
        init.CopyFrom(nh.from_array(a, init.name))
        changed += 1
    if changed != 12:
        raise ValueError(f"bentuk model tidak dikenal ({changed} dari 12 tabel ditemukan); pakai ekspor ONNX statis YOLOv5")
    g.output[0].type.tensor_type.shape.dim[1].dim_value = sum(rows.values())
    del g.value_info[:]
    onnx.checker.check_model(model)
    return onnx.shape_inference.infer_shapes(model, strict_mode=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--height", type=int, default=256)
    ap.add_argument("--width", type=int, default=320)
    args = ap.parse_args()
    onnx.save(convert(onnx.load(args.src), args.height, args.width), args.dst)
    print("dibuat", args.dst)
