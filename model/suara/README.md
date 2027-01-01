# Model suara vest

| Berkas | Isi |
|---|---|
| `yamnet.onnx` | YAMNet (Google, lisensi Apache 2.0): 521 jenis suara. Dipakai untuk teriakan dan tangisan |
| `build_yamnet.py` | Membuat `yamnet.onnx` dari bobot resmi `yamnet.h5` |
| `tolong.onnx` | Pengenal kata "tolong". **Belum ada**: dilatih dari rekaman sendiri, caranya di bawah |

Masukan semua model sama: log-mel `[N, 96, 64]` dari `sbc/guardian/audio/mel.py`. Mengubah `mel.py` berarti kedua model harus dibuat ulang.

`yamnet.onnx` dibandingkan dengan model Keras berbobot sama: selisih skor terbesar 0,0044.


## Membuat `tolong.onnx`
1. **Izin dulu.** Untuk anak: izin tertulis orang tua. Pakai nama samaran (`anak07`).
2. **Rekam ±30 orang, termasuk anak-anak**, dengan vest dipakai seperti biasa dan guardian berjalan (±3 menit per orang):
   ```bash
   cd sbc && .venv/bin/python tools/record_voice.py --orang anak07
   ```
   Alat ini meminta teriakan "tolong", teriakan tanpa kata, dan kata yang mirip ("kosong", "potong", "dorong"). Rekam sebagian di
   ruang ramai. Percakapan dan suara kelas tanpa "tolong" bisa ditaruh sendiri di `rekaman/<nama>/lain/` (WAV, maks ±3 detik).
3. **Latih di laptop** (salin dulu folder `model/suara/rekaman/`; butuh `pip install torch onnx onnxruntime numpy` dan ffmpeg):
   ```bash
   python model/suara/train_tolong.py
   ```
   Hasil yang dicetak berasal dari orang yang **tidak** ikut dilatih. Yang dicari: "tolong" dikenali ≥ 80% dan suara lain salah
   dikira "tolong" ≤ 1%.
4. Salin `tolong.onnx` ke folder ini di vest, lalu `sudo systemctl restart guardian`. `help_call` aktif otomatis.

**Repo ini publik.** `rekaman/` sudah di-ignore; jangan memaksanya masuk git.

Skrip ini sudah diuji dengan kata pengganti "stop" dari Mini Speech Commands (150 orang, 30 di antaranya hanya untuk menguji). Itu hanya
membuktikan alurnya jalan; ketepatan untuk "tolong" yang diteriakkan anak **belum diketahui** sebelum ada rekamannya.
