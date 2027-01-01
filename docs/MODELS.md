# Riwayat model deteksi senjata (M8)

Terakhir diperbarui: 12-12-2026. Semua model: YOLOv5n, input 320×320, ONNX opset ekspor Ultralytics,
output `[1, 6300, 5+C]` (format `vision.arch: yolov5`). File `.onnx` **tidak masuk git** (`sbc/models/*.onnx`
di-.gitignore), jadi rollback bergantung pada file di disk Orange Pi. Cek integritas dengan `sha256sum`.

## Ringkasan versi

| Versi | File di `sbc/models/` | Kelas (urutan indeks) | Val mAP50 | Status |
|---|---|---|---|---|
| **v6** | `yolov5n_gunting_pisau_v6.onnx` | `gunting, pisau` (sama dengan v5) | **0.775** (gunting 0.713, pisau 0.830) | **AKTIF sejak 12-12-2026** |
| v5 | `yolov5n_gunting_pisau_v5.onnx` | `gunting, pisau` (**urutan beda dari v3**) | 0.737 (gunting 0.683, pisau 0.791) | Cadangan (aktif 08-12 → 12-12-2026) |
| v4 | `yolov5n_gunting_v4.onnx` | `gunting` | 0.785 | Cadangan (aktif 04-12 → 08-12-2026) |
| v3 | `yolov5n_pisau_gunting_v3.onnx` | `pisau, gunting` | 0.765 (pisau 0.903, gunting 0.622) | Cadangan (aktif 04-12-2026 siang) |
| v2 (s2) | `yolov5n_weapon_s2.onnx` | `pisau, celurit, parang_golok, gunting, tongkat_pemukul` | 0.723 | Cadangan (aktif 02-12 → 04-12-2026) |
| v1 (s1) | `yolov5n_weapon_multi.onnx` | sama dengan v2 (5 kelas, efektif 3) | 0.832 | Cadangan (aktif 30-11 → 02-12-2026) |
| v0 | `yolov5n_weapon.onnx` | `senjata_tajam` | 0.904 | Cadangan (aktif 27-11 → 30-11-2026) |

Catatan: mAP antar-versi **tidak sebanding langsung** karena set validasi dan jumlah kelas berbeda.

## Detail per versi

### v6 — `yolov5n_gunting_pisau_v6.onnx` (aktif)
- sha256 `dd9c11b639127fbd2118fca962c49666b7038d3516c1ea62435de72f319cb2a7`
- Sumber: `model/hasil_v6/yolov5n_gunting_pisau_v6.onnx` (= `model/hasil_v6/train/weights/best.onnx`; `best.pt`/`last.pt` ikut).
- Training: dari `yolov5n.pt` (COCO), `data_v6.yaml`, 150 epoch (patience 30), batch 64, imgsz 320, run `gunting_pisau_v6`.
  Hyp sama dengan v3–v5. Metadata ONNX: `{0: 'gunting', 1: 'pisau'}` → urutan sama dengan v5; `names` `[gunting, pisau]`.
- Val (best = epoch 130): P 0.833, R 0.706, mAP50 **0.775** (PR curve: gunting 0.713, pisau 0.830), mAP50-95 0.441.
  Epoch terakhir (149) 0.771 → konvergen. Confusion matrix val: gunting 68 % benar (32 % lolos), pisau 83 % (17 % lolos);
  deteksi palsu di latar 48 % gunting / 52 % pisau.
- Test (`model/hasil_v6/test/`): mAP50 **0.418** — gunting 0.469 (v5 0.501), pisau **0.367** (v5 0.010). Pisau di test
  akhirnya terdeteksi (35 % benar, 65 % lolos); gunting 38 % benar. 94 % deteksi palsu di latar berlabel `gunting`.
- Benchmark Orange Pi (12-12-2026, ONNX 2 thread, guardian berhenti): infer 209 ms (p95 233), total 218 ms, **4.6 FPS**,
  RAM 114 MB, suhu 71 → 82 °C (CPU sudah panas sebelum uji; latensi sedikit lebih tinggi dari v5 kemungkinan karena itu).
- **Varian 320×256 (dipakai sejak 01-01-2027):** `model/hasil_v6/yolov5n_gunting_pisau_v6_320x256.onnx`, bobot sama, dibuat
  dengan `sbc/tools/make_rect_model.py`. sha256 `acde396e40e8513aa427299c15e06015bf8f15d231bd3a98f387794af52298ac`.
  Dibanding 320×320 pada 400 potongan gambar validasi (conf 0,25): 47 vs 51 deteksi, 44 sama, beda keyakinan rata-rata
  0,018; inferensi ±20 % lebih cepat di komputer. mAP belum dihitung ulang, dan belum di-benchmark di Orange Pi.
- Dibanding v5: val naik (0.737 → 0.775), test naik banyak (0.256 → 0.418) terutama pisau.

### v5 — `yolov5n_gunting_pisau_v5.onnx`
- sha256 `4f800bc86234002dfd16ae202a9f2e4ef33b4ccc5cc909b99f004f1f8615202f`
- Sumber: `model/hasil_v5/yolov5n_gunting_pisau.onnx` (= `model/hasil_v5/train/weights/best.onnx`; `best.pt`/`last.pt` ikut).
- Training: dari `yolov5n.pt` (COCO), `data_v5.yaml`, 150 epoch (patience 30), batch 64, imgsz 320, run `gunting_pisau_v5`.
  Hyp sama dengan v3/v4. Metadata ONNX: `{0: 'gunting', 1: 'pisau'}` → **urutan kelas kebalikan v3**; `names` di config
  wajib `[gunting, pisau]`.
- Val (best = epoch 149, epoch terakhir): P 0.797, R 0.653, mAP50 **0.737** (gunting 0.683, pisau 0.791), mAP50-95 0.392.
  Best di epoch terakhir → kurva mungkin masih naik sedikit. Confusion matrix val: gunting 67 % benar (30 % lolos),
  pisau 78 % (21 % lolos); deteksi palsu di latar 43 % gunting / 57 % pisau.
- Test (`model/hasil_v5/test/`): mAP50 0.256 — gunting **0.501** (v4 0.426, v3 0.271), pisau **0.010**. 93 % pisau test
  jadi background (pola sama dengan v3/v2: pisau test hampir selalu 0) → kemungkinan masalah set test pisau (indeks
  label/domain), belum dicek.
- Benchmark Orange Pi (08-12-2026, ONNX 2 thread, guardian berhenti): infer 199 ms (p95 206), total 208 ms, **4.8 FPS**,
  RAM 119 MB, suhu 56 → 64 °C.
- Dibanding v4: gunting di val sedikit turun (0.785 → 0.683) tapi di test naik (0.426 → 0.501); pisau kembali terdeteksi.

### v4 — `yolov5n_gunting_v4.onnx`
- sha256 `4052f6f10232f9fe5670514512c95cc8f9f1d252fbfd0bba775502d916aaedba`
- Sumber: `model/hasil_v4/yolov5n_gunting.onnx` (= `model/hasil_v4/train/weights/best.onnx`; `best.pt`/`last.pt` ikut).
- Training: dari `yolov5n.pt` (COCO), `data_v4.yaml`, 150 epoch (patience 30), batch 64, imgsz 320, run `gunting_v4`.
  Hyp sama dengan v3 (lr0 0.01, mosaic 1.0, mixup 0.05, scale 0.6, degrees 5, hsv_s 0.8). Metadata ONNX: `{0: 'gunting'}`.
- Val (best = epoch 146): P 0.796, R 0.713, mAP50 0.785, mAP50-95 0.396. Puncak mAP50 0.796 (epoch 137); kurva datar
  di akhir → konvergen.
- Test (`model/hasil_v4/test/`): mAP50 **0.426** (v3 gunting 0.271, v2 0.303). Confusion matrix: 46 % gunting
  terdeteksi, 54 % lolos jadi background.
- Cek cepat di frame rekaman `S006_gunting3` (conf 0.45, 41 frame): v4 16/41 frame, v3 8/41. **Bias:** S006 direkam
  04-12, kemungkinan ikut data training v4. Alarm palsu di latar tanpa gunting **belum diukur** (belum ada rekaman negatif).
- Benchmark Orange Pi (04-12-2026, ONNX 2 thread, guardian berhenti): infer 190 ms (p95 195), total 199 ms, **5.0 FPS**,
  RAM 110 MB, suhu 65 → 74 °C. Sama dengan v3.
- Konsekuensi (keputusan user 04-12): **pisau tidak lagi terdeteksi**. Hanya gunting yang memicu `weapon`.
- Override web (`config_overrides.vision.classes` di DB) masih berisi 5 nama lama. Tidak masalah karena `gunting` ada
  di dalamnya; kelas yang tidak ada di model diabaikan.

### v3 — `yolov5n_pisau_gunting_v3.onnx`
- sha256 `2e0035684368969e8bdb915f408aed4c9017466b9b5a87269e08233330f5a69e`
- Sumber: `model/hasil_v3/yolov5n_pisau_gunting.onnx` (= `model/hasil_v3/train/weights/best.onnx`; `best.pt`/`last.pt` ikut di folder itu).
- Training: dari `yolov5n.pt` (COCO), `data_v3.yaml`, 150 epoch, batch 64, imgsz 320, run `pisau_gunting_v3`.
  Hyp: lr0 0.01, mosaic 1.0, mixup 0.05, scale 0.6, degrees 5, hsv_s 0.8. Metadata ONNX: `{0: 'pisau', 1: 'gunting'}`.
- Val (best = epoch 137): P 0.788, R 0.762, mAP50 0.765 (pisau 0.903, gunting 0.622), mAP50-95 0.349.
  Kurva masih naik pelan sampai epoch 149 (mAP50 0.760) → konvergen, tidak overfit jelas.
- Test (`model/hasil_v3/test/`): mAP50 **0.135** (pisau **0.000**, gunting 0.271). Confusion matrix: semua pisau
  test jadi background, 98 % deteksi palsu di latar berlabel `gunting`. Pola pisau 0.000 sama persis dengan test v2
  → kemungkinan besar masalah **set test** (indeks kelas label test tidak cocok dengan `data_v3.yaml`, atau
  domain sangat berbeda), bukan modelnya. Perlu dicek: buka beberapa label test dan bandingkan indeks kelasnya.
- Benchmark Orange Pi (04-12-2026, ONNX 2 thread, 320, guardian berhenti): infer 190 ms (p95 196), total 199 ms,
  **5.0 FPS**, RAM 113 MB, suhu 64 → 71 °C. Sama dengan v2 (model sama besar).
- Konsekuensi: `celurit`, `parang_golok`, `tongkat_pemukul` **tidak lagi terdeteksi** (dipastikan user 01-01-2027). Hanya pisau dan gunting yang memicu `weapon_detected`.

### v2 (s2) — `yolov5n_weapon_s2.onnx`
- sha256 `d2a88a360cd8099c29d2f69e09d4bf467baeed512a7ff4accc1cb95cdfcd2ce9`
- Sumber: `model/runs/weapon_v5n_s2_multi/weights/best.onnx` (+ `best.pt`, `last.pt`).
- Training: fine-tune dari `weapon_v5n_s1_multi/weights/best.pt`, `data_s2.yaml`, epoch 80 (patience 20, berhenti di epoch 21).
- Val: mAP50 0.723 (pisau 0.858, celurit 0.799, gunting 0.714, parang_golok 0.520), mAP50-95 0.39, P 0.81, R 0.63;
  `tongkat_pemukul` tanpa data. Best = epoch 0 (fine-tune menurunkan metrik).
- Test (`model/runs/weapon_v5n_s2_multi_test`): mAP50 0.151 (pisau 0.000, gunting 0.303).
- Benchmark Orange Pi: infer 197 ms, total 205 ms, 4.9 FPS, RAM 112 MB.

### v1 (s1) — `yolov5n_weapon_multi.onnx`
- sha256 `fc5e45080e8da5afbad982da27487680d0e639121fb58e1677594b739c3ad67d` (salinan juga di `model/yolov5n_weapon_multi.onnx`)
- Sumber: `model/runs/weapon_v5n_s1_multi/weights/` ; notebook `sbc/models/train_multiclass.ipynb`.
- Training: dari `yolov5n.pt`, `dataset_s1/data.yaml` (data publik), 150 epoch.
- Val: mAP50 0.832 (pisau 0.885, gunting 0.819, celurit 0.792), mAP50-95 ≈ 0.48, P ≈ 0.87, R ≈ 0.73.
  `parang_golok` dan `tongkat_pemukul` tanpa label.
- Benchmark Orange Pi: infer 193 ms, total 201 ms, 5.0 FPS, RAM 118 MB.

### v0 — `yolov5n_weapon.onnx`
- sha256 `ac516f78d6ee1a9bd8ed732e4a2f8de92d9f8e0c9fd3ff1aaec430660cbc32cb`
- Satu kelas `senjata_tajam` (K13 awal), notebook `model/train.ipynb`. Val mAP50 0.904, R 0.82.

## Cara kembali ke model lama (rollback)

1. Pastikan file ada dan hash cocok: `sha256sum sbc/models/<file>.onnx`.
2. Ubah tiga baris di `sbc/config.yaml` bagian `vision`:

   | Versi | `model` | `names` dan `classes` |
   |---|---|---|
   | v6 | `models/yolov5n_gunting_pisau_v6.onnx` | `[gunting, pisau]` |
   | v5 | `models/yolov5n_gunting_pisau_v5.onnx` | `[gunting, pisau]` |
   | v4 | `models/yolov5n_gunting_v4.onnx` | `[gunting]` |
   | v3 | `models/yolov5n_pisau_gunting_v3.onnx` | `[pisau, gunting]` |
   | v2 | `models/yolov5n_weapon_s2.onnx` | `[pisau, celurit, parang_golok, gunting, tongkat_pemukul]` |
   | v1 | `models/yolov5n_weapon_multi.onnx` | `[pisau, celurit, parang_golok, gunting, tongkat_pemukul]` |
   | v0 | `models/yolov5n_weapon.onnx` | `[senjata_tajam]` |

3. `sudo systemctl restart guardian`, lalu cek `journalctl -u guardian -f` → `detector siap: <file>`.

Pengaman (04-12-2026): bila jumlah `vision.names` tidak sama dengan jumlah kelas model, detector memakai nama
dari metadata ONNX (log `jumlah vision.names (...) != kelas model (...); pakai nama dari metadata model`).
Label kotak tetap benar, tapi `classes` tetap harus disesuaikan, karena hanya kelas di `classes` yang memicu alarm.

Jangan hapus `model/runs/`, `model/hasil_v3/`, `model/hasil_v4/`, `model/hasil_v5/`, dan `model/hasil_v6/`: di sana ada `best.pt` untuk fine-tune lanjutan dan grafik metrik.
Kedua folder belum masuk git (untracked); `.pt`/`.onnx` ±4–7 MB per file.

## Menambah versi baru
Salin ke `sbc/models/` dengan nama berversi (jangan menimpa file lama), catat sha256 + sumber + metrik val/test +
benchmark (`tools/bench_detector.py --model ... --threads 2`) di sini, lalu ubah `config.yaml` dan PROGRESS.md.
