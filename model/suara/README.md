# Model suara vest

| Berkas | Isi |
|---|---|
| `yamnet.onnx` | YAMNet (Google, lisensi Apache 2.0): 521 jenis suara. Dipakai untuk teriakan dan tangisan |
| `build_yamnet.py` | Membuat `yamnet.onnx` dari bobot resmi `yamnet.h5` |
| `tolong.onnx` | Pengenal kata "tolong". **Belum ada**: dilatih dari rekaman sendiri, caranya di bawah |

Masukan semua model sama: log-mel `[N, 96, 64]` dari `sbc/guardian/audio/mel.py`. Mengubah `mel.py` berarti kedua model harus dibuat ulang.

`yamnet.onnx` dibandingkan dengan model Keras berbobot sama: selisih skor terbesar 0,0044.

