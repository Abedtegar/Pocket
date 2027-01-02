"""MoViNet-A0-Stream (Kondratyuk dkk. 2021) dengan bobot resmi Kinetics-600 -> ONNX sesuai KONTRAK.md bagian 1.

    pip install torch onnx onnxscript onnxruntime opencv-python-headless "tensorflow-cpu==2.19.*" "tf-keras==2.19.*"
    curl -O https://storage.googleapis.com/tf_model_garden/vision/movinet/movinet_a0_stream.tar.gz   # Apache-2.0
    mkdir -p work && tar xf movinet_a0_stream.tar.gz -C work
    python ekspor_movinet.py work/movinet_a0_stream/ckpt-1              # tambah --banding untuk mencocokkan dengan TF

Hasil di work/:
  kecepatan_BELUM_TERLATIH.onnx   hanya untuk mengukur kecepatan (P1). Kepala "perkelahian"-nya acak, skornya tidak berarti.
  movinet_a0.pt                   bobot awal untuk latih_movinet.py.

Satu beda sengaja dari aslinya: rata-rata ingatan dibatasi INGATAN gambar. Aslinya merata-ratakan sejak gambar pertama, jadi setelah
beberapa menit menyala satu perkelahian hampir tidak mengubah hasilnya. Sampai gambar ke-INGATAN hitungannya sama persis.
"""
import argparse
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

SIZE = 172
INGATAN = 25        # gambar; 5 detik pada 5 fps (awal)
# keluaran, lebar dalam, (kernel waktu, kernel ruang), langkah. Urutan sama dengan makalah, tabel MoViNet-A0
BLOCKS = [(8, 24, (1, 5), 2),
          (32, 80, (3, 3), 2), (32, 80, (3, 3), 1), (32, 80, (3, 3), 1),
          (56, 184, (5, 3), 2), (56, 112, (3, 3), 1), (56, 184, (3, 3), 1),
          (56, 184, (5, 3), 1), (56, 184, (3, 3), 1), (56, 184, (3, 3), 1), (56, 184, (3, 3), 1),
          (104, 384, (5, 3), 2), (104, 280, (1, 5), 1), (104, 280, (1, 5), 1), (104, 344, (1, 5), 1)]


def same(size, k, stride):
    """Bantalan SAME ala TensorFlow: bisa tidak simetris."""
    total = max((-(-size // stride) - 1) * stride + k - size, 0)
    return (total // 2, total - total // 2) * 2


class ConvBN(nn.Module):
    def __init__(self, inp, out, size=1, k=1, stride=1, groups=1):
        super().__init__()
        self.pad = same(size, k, stride)
        self.conv = nn.Conv2d(inp, out, k, stride, groups=groups, bias=False)
        self.bn = nn.BatchNorm2d(out, eps=1e-3)

    def forward(self, x):
        return self.bn(self.conv(F.pad(x, self.pad) if any(self.pad) else x))


class Block(nn.Module):
    def __init__(self, inp, out, wide, kernel, stride, size):
        super().__init__()
        self.kt, self.size_out = kernel[0], -(-size // stride)
        self.expand = ConvBN(inp, wide)
        self.spatial = ConvBN(wide, wide, size, kernel[1], stride, wide)
        if self.kt > 1:
            self.temporal = nn.Conv2d(wide, wide, (self.kt, 1), groups=wide, bias=False)
            self.temporal_bn = nn.BatchNorm2d(wide, eps=1e-3)
        hidden = int(wide * 0.5 + 4) // 8 * 8
        self.se_reduce, self.se_expand = nn.Conv2d(wide * 2, hidden, 1), nn.Conv2d(hidden, wide, 1)
        self.project = ConvBN(wide, out)
        self.stride, self.skip = stride, ConvBN(inp, out) if inp != out or stride > 1 else None
        if stride > 1:                              # AveragePooling SAME: bantalannya tidak ikut dirata-rata
            self.pool_pad = same(size, 3, stride)
            ones = F.avg_pool2d(F.pad(torch.ones(1, 1, size, size), self.pool_pad), 3, stride)
            self.register_buffer("pool_scale", 1 / ones, persistent=False)

    def forward(self, x, b, buffer, average):
        """x: [b*t, c, h, w]. Kembali: hasil, ingatan gerak, ingatan rata-rata."""
        y = F.hardswish(self.spatial(F.hardswish(self.expand(x))))
        if self.kt > 1:
            n = self.size_out
            seq = y.reshape(b, -1, y.shape[1], n * n).transpose(1, 2)               # [b, c, t, h*w]
            seq = torch.cat([buffer, seq], 2)
            buffer = seq[:, :, 1 - self.kt:]
            y = F.hardswish(self.temporal_bn(self.temporal(seq))).transpose(1, 2).reshape(-1, y.shape[1], n, n)
        now = y.mean((2, 3))
        mean, last = average(now)
        gate = self.se_expand(F.hardswish(self.se_reduce(torch.cat([mean, now], 1)[:, :, None, None])))
        y = self.project(y * F.hardsigmoid(gate))
        if self.stride > 1:
            x = F.avg_pool2d(F.pad(x, self.pool_pad), 3, self.stride) * self.pool_scale
        return y + (x if self.skip is None else self.skip(x)), buffer, last


class MoViNet(nn.Module):
    def __init__(self, classes=1, memory=INGATAN):
        super().__init__()
        self.memory = memory
        self.stem = ConvBN(3, 8, SIZE, 3, 2)
        size, inp, self.blocks = SIZE // 2, 8, nn.ModuleList()
        for out, wide, kernel, stride in BLOCKS:
            self.blocks.append(Block(inp, out, wide, kernel, stride, size))
            size, inp = self.blocks[-1].size_out, out
        self.project = ConvBN(inp, 480)
        self.head, self.classifier = nn.Linear(480, 2048), nn.Linear(2048, classes)

    def zeros(self, b=1):
        """Ingatan kosong: nama -> tensor."""
        state = {"jumlah": torch.zeros(1, 1)}
        for i, k in enumerate(self.blocks):
            wide = k.expand.conv.out_channels
            if k.kt > 1:
                state[f"gerak{i}"] = torch.zeros(b, wide, k.kt - 1, k.size_out ** 2)
            state[f"rata{i}"] = torch.zeros(b, wide)
        return {**state, "rata_akhir": torch.zeros(b, 480)}

    def forward(self, images, state):
        """images [b, t, 3, 172, 172] -> logit [b, t, kelas] per gambar, dan ingatan baru."""
        b, t = images.shape[:2]
        new = {"jumlah": torch.clamp(state["jumlah"] + t, max=self.memory)}

        def averager(name):
            def average(x):                         # [b*t, c] -> rata-rata berjalan di tiap gambar
                last, out = state[name], []
                for i, now in enumerate(x.reshape(b, t, -1).unbind(1)):
                    last = last + (now - last) / torch.clamp(state["jumlah"] + i + 1, max=self.memory)
                    out.append(last)
                new[name] = last
                return torch.stack(out, 1).reshape(b * t, -1), last
            return average

        x = F.hardswish(self.stem(images.reshape(b * t, 3, SIZE, SIZE)))
        for i, block in enumerate(self.blocks):
            x, buffer, _ = block(x, b, state.get(f"gerak{i}"), averager(f"rata{i}"))
            if buffer is not None:
                new[f"gerak{i}"] = buffer
        x, _ = averager("rata_akhir")(F.hardswish(self.project(x)).mean((2, 3)))
        return self.classifier(F.silu(self.head(x))).reshape(b, t, -1), {k: new[k] for k in state}


def load_official(ckpt):
    """Bobot resmi -> MoViNet 600 kelas. Gagal bila ada satu saja bobot yang tidak terpakai atau salah bentuk."""
    import tensorflow as tf
    reader = tf.train.load_checkpoint(ckpt)
    unused = {k for k in reader.get_variable_to_shape_map() if k.startswith("model/")}
    model = MoViNet(600)

    def put(param, key):
        key = f"model/layer_with_weights-{key}/.ATTRIBUTES/VARIABLE_VALUE"
        v = reader.get_tensor(key)
        unused.remove(key)
        if v.ndim == 4:                             # depthwise [h,w,c,1] -> [c,1,h,w]; biasa [h,w,i,o] -> [o,i,h,w]
            v = v.transpose(2, 3, 0, 1) if "depthwise" in key else v.transpose(3, 2, 0, 1)
        v = torch.from_numpy(np.array(v))
        if param.dim() == 2:
            v = v[:, :, 0, 0]
        assert param.shape == v.shape, (key, param.shape, v.shape)
        param.data.copy_(v)

    def bn(m, key):
        for p, leaf in ((m.weight, "gamma"), (m.bias, "beta"), (m.running_mean, "moving_mean"), (m.running_var, "moving_variance")):
            put(p, f"{key}/{leaf}")

    def convbn(m, key, leaf="kernel"):
        put(m.conv.weight, f"{key}/_conv/_conv/{leaf}")
        bn(m.bn, f"{key}/_batch_norm")

    def dense(m, key):
        put(m.weight, f"{key}/_conv/_conv/kernel")
        put(m.bias, f"{key}/_conv/_conv/bias")

    with torch.no_grad():
        convbn(model.stem, "0/layer_with_weights-0/_stem")
        for i, b in enumerate(model.blocks, 1):
            at = f"0/layer_with_weights-{i}"
            convbn(b.expand, f"{at}/_expansion")
            convbn(b.spatial, f"{at}/_feature", "depthwise_kernel")
            if b.kt > 1:
                put(b.temporal.weight, f"{at}/_feature/_conv_temporal/_conv/depthwise_kernel")
                bn(b.temporal_bn, f"{at}/_feature/_batch_norm_temporal")
            dense(b.se_reduce, f"{at}/_attention/_se_reduce")
            dense(b.se_expand, f"{at}/_attention/_se_expand")
            convbn(b.project, f"{at}/_projection")
            if b.skip is not None:
                convbn(b.skip, f"{at}/_skip/_projection")
            scale = torch.zeros(())                 # skala "rezero" digabung ke batch-norm terakhir blok
            put(scale, f"{at}/_mobile_bottleneck/_rezero/scale")
            b.project.bn.weight *= scale
            b.project.bn.bias *= scale
        convbn(model.project, f"0/layer_with_weights-{len(BLOCKS) + 1}/_project")
        dense(model.head, "1/_head")
        dense(model.classifier, "1/_classifier")
    assert not unused, f"bobot tidak terpakai: {sorted(unused)}"
    return model.eval()


def export(model, dst, note, output=torch.sigmoid):
    """Satu gambar per panggilan; ingatan menjadi pasangan in_<nama>/out_<nama>."""
    import onnx

    class Step(nn.Module):
        def __init__(self):
            super().__init__()
            self.model = model

        def forward(self, image, *state):
            logit, new = self.model(image[:, None], dict(zip(names, state)))
            return (output(logit[:, 0]), *new.values())

    zeros = model.eval().cpu().zeros()
    names = list(zeros)
    torch.onnx.export(Step().eval(), (torch.zeros(1, 3, SIZE, SIZE), *zeros.values()), str(dst), opset_version=17, dynamo=False,
                      input_names=["image"] + ["in_" + n for n in names], output_names=["prob"] + ["out_" + n for n in names])
    m = onnx.load(str(dst))
    onnx.helper.set_model_props(m, {"catatan": note})
    onnx.checker.check_model(m)
    onnx.save(m, str(dst))
    print(f"{dst}: {Path(dst).stat().st_size / 1e6:.1f} MB, {len(names)} ingatan")


def compare(model, ckpt, work, frames=50):
    """Keluaran Kinetics-600 TF asli (tf-models-official) lawan torch dan ONNX, gambar demi gambar pada video buatan."""
    import onnxruntime as ort
    import tensorflow as tf
    from official.projects.movinet.modeling import movinet, movinet_model
    backbone = movinet.Movinet("a0", causal=True, conv_type="2plus1d", se_type="2plus3d", activation="hard_swish",
                               gating_activation="hard_sigmoid", use_external_states=True,
                               input_specs=tf.keras.layers.InputSpec(shape=[1, 1, SIZE, SIZE, 3]))
    ref = movinet_model.MovinetClassifier(backbone, num_classes=600, output_states=True,
                                          input_specs={"image": tf.keras.layers.InputSpec(shape=[1, 1, SIZE, SIZE, 3])})
    tf.train.Checkpoint(model=ref).restore(ckpt).assert_existing_objects_matched()
    model.memory = 10 ** 9                          # tanpa batas, seperti aslinya
    export(model, work / "kinetics600.onnx", "pembanding Kinetics-600", output=lambda x: x)
    sess = ort.InferenceSession(str(work / "kinetics600.onnx"), providers=["CPUExecutionProvider"])
    outs = [o.name for o in sess.get_outputs()]
    yy, xx = np.mgrid[:SIZE, :SIZE] / SIZE
    rng, worst = np.random.default_rng(0), {"logit torch": 0, "logit onnx": 0, "peluang onnx": 0}
    s_tf, s_pt = ref.init_states([1, 1, SIZE, SIZE, 3]), model.zeros()
    s_ox = {"in_" + k: v.numpy() for k, v in s_pt.items()}
    clip, same_top, softmax = [], 0, lambda x: np.exp(x - x.max()) / np.exp(x - x.max()).sum()
    for i in range(frames):                         # bola terang bergerak di atas pola warna + derau
        ball = np.exp(-((xx - .5 - .35 * np.cos(i / 4)) ** 2 + (yy - .5 - .35 * np.sin(i / 3)) ** 2) * 60)
        img = np.stack([xx * .6, yy * .6, .3 + .3 * np.sin(6 * xx + i / 5)], -1) + ball[..., None] * .7
        img = np.clip(img + rng.normal(0, .05, img.shape), 0, 1).astype(np.float32)
        a, s_tf = ref({**s_tf, "image": tf.constant(img[None, None])})
        a, chw = a.numpy().ravel(), img.transpose(2, 0, 1)[None]
        clip.append(chw)
        with torch.no_grad():
            b, s_pt = model(torch.from_numpy(chw[None]), s_pt)
        c, *new = sess.run(outs, {"image": chw, **s_ox})
        s_ox = {"in_" + n[4:]: v for n, v in zip(outs[1:], new)}
        for name, d in (("logit torch", a - b.numpy().ravel()), ("logit onnx", a - c.ravel()),
                        ("peluang onnx", softmax(a) - softmax(c.ravel()))):
            worst[name] = max(worst[name], float(np.abs(d).max()))
        same_top += a.argmax() == c.argmax()
    with torch.no_grad():
        whole = model(torch.from_numpy(np.stack(clip, 1)), model.zeros())[0][0, -1].numpy()
    print(f"{frames} gambar, selisih terbesar dari TF: {worst}; kelas teratas sama {same_top}/{frames}; "
          f"rentang logit TF terakhir {a.min():.2f}..{a.max():.2f}")
    print(f"satu potongan utuh lawan gambar demi gambar (torch lawan TF): {np.abs(whole - a).max():.2g}")
    model.memory = INGATAN


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt")
    ap.add_argument("--banding", action="store_true", help="cocokkan dengan TF asli; butuh paket tf-models-official")
    args = ap.parse_args()
    work = Path(__file__).parent / "work"
    work.mkdir(exist_ok=True)
    net = load_official(args.ckpt)
    if args.banding:
        compare(net, args.ckpt, work)
    torch.manual_seed(0)
    net.classifier = nn.Linear(2048, 1)
    nn.init.normal_(net.classifier.weight, std=0.01)
    nn.init.zeros_(net.classifier.bias)
    torch.save(net.state_dict(), work / "movinet_a0.pt")
    export(net, work / "kecepatan_BELUM_TERLATIH.onnx", "BELUM TERLATIH: hanya untuk mengukur kecepatan")
