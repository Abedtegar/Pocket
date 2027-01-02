# Model perkelahian

Status: **belum ada model terlatih.** Bentuk model dan data: `KONTRAK.md`. Alasan dan target: `docs/RANCANGAN_PERKELAHIAN_DAN_TOLONG.md`.

| Berkas | Isi |
|---|---|
| `buat_tiruan.py` | Model tiruan "merah = berkelahi" untuk test dan simulator |
| `ekspor_movinet.py` | Bobot resmi MoViNet-A0-Stream → ONNX untuk mengukur kecepatan, dan bobot awal untuk melatih |
| `latih_movinet.py` | Melatih lanjutan dari rekaman |
| `latih_yolo.py` | YOLOv5n satu kelas sebagai pembanding |
| `skor.py` | Model → CSV `session,t,prob`, untuk kedua model |
| `data.py`, `evaluasi.py` | Membaca rekaman; menilai CSV menurut target |
| `work/` | Semua hasil. Di-ignore: **jangan pernah masuk git** (repo publik) |

## Simulator
```bash
pip install onnx numpy && python model/perkelahian/buat_tiruan.py
```
Arahkan `fight.model` ke `../model/perkelahian/work/tiruan.onnx`, lalu kirim gambar merah. Kembalikan setelah selesai.

## P1: ukur di Orange Pi
1. Di laptop, buat `work/kecepatan_BELUM_TERLATIH.onnx` (perintahnya di awal `ekspor_movinet.py`), lalu salin ke folder yang sama di vest.
   Kepala "perkelahian"-nya acak: **jangan dijadikan `perkelahian.onnx`**, hasilnya tidak berarti.
2. Pasang papan di dalam casing seperti saat dipakai, mikrofon menyala. Matikan YOLO milik guardian supaya tidak terhitung dua kali:
   `vision.enabled: false` di `config.yaml`, sakelar perkelahian Mati, lalu `sudo systemctl restart guardian`. Deteksi suara tetap berjalan.
3. Ukur ±40 menit:
   ```bash
   cd sbc && .venv/bin/python tools/bench_fight.py --model ../model/perkelahian/work/kecepatan_BELUM_TERLATIH.onnx
   ```
4. Catat seluruh keluarannya di `docs/PROGRESS.md`, kembalikan `vision.enabled: true`, restart guardian.

Lulus bila perkelahian 5 fps, waktu hitung YOLO naik ≤ 10%, RAM sisa ≥ 100 MB (awal), dan suhu < 68 °C. Bila YOLO saja sudah ≥ 68 °C,
selesaikan pendinginan dulu. Alat ini tidak menghentikan model saat panas, jadi suhunya adalah keadaan terburuk.

## P4: melatih (laptop atau server GPU)
```bash
cd model/perkelahian
python latih_movinet.py --data ../../sbc/dataset_raw          # -> work/movinet.onnx
python latih_yolo.py siapkan                                  # lalu beri kotak, lihat awal berkasnya
python latih_yolo.py latih                                    # -> work/yolo.onnx
python skor.py work/movinet.onnx --keluar work/skor_movinet.csv
python evaluasi.py work/skor_movinet.csv                      # ulangi untuk YOLO
```
Model yang lolos target disalin menjadi `perkelahian.onnx`. YOLO tidak memenuhi `KONTRAK.md` bagian 1, jadi bila YOLO yang menang,
program vest perlu diubah dulu.

## Yang sudah dibuktikan (02-01-2027, di komputer biasa, bukan Orange Pi)
- Semua bobot resmi terpakai. Dibandingkan dengan model TensorFlow asli (600 kelas Kinetics) pada 50 gambar buatan, satu per satu: selisih logit
  terbesar 0,00086 (rentang logit ±7), selisih peluang terbesar 0,00004, kelas teratas sama 50 dari 50.
- **Satu beda sengaja:** rata-rata ingatan dibatasi 25 gambar (5 detik, awal). Aslinya merata-ratakan sejak model dinyalakan, padahal vest menyala
  berjam-jam. Pada video buatan, skor tertinggi selama perkelahian setelah 5 menit tenang: 0,82 dengan batas, 0,05 tanpa batas.
  Perbandingan dengan TensorFlow di atas dilakukan tanpa batas itu.
- Alur latih → skor → evaluasi jalan pada video kotak bergerak buatan. Itu bukan bukti ketepatan.
- Tahap `latih_yolo.py latih` **belum pernah dijalankan**: butuh YOLOv5 dan label kotak.

## Lisensi
| Yang dipakai | Lisensi |
|---|---|
| Bobot dan rancangan MoViNet (TensorFlow Model Garden) | Apache-2.0 |
| YOLOv5 dan `yolov5n.pt` (Ultralytics) | AGPL-3.0 |
| PyTorch, ONNX, ONNX Runtime, TensorFlow (hanya alat) | BSD-3, Apache-2.0, MIT, Apache-2.0 |

Bobot MoViNet dilatih dari Kinetics-600 (video YouTube). Lisensi data latih lanjutan dicatat di `DATA_PUBLIK.md`.
