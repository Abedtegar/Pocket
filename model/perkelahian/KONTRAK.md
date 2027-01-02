# Kontrak deteksi perkelahian

Rancangan: `docs/RANCANGAN_PERKELAHIAN_DAN_TOLONG.md`. Berkas ini titik temu antara model, program vest, dashboard, dan data.
Mengubah satu bagian berarti mengubah semua pemakainya.

## 1. Model ONNX (`model/perkelahian/perkelahian.onnx`, belum ada sampai P4)
- Masukan `image`: float32 `[1,3,172,172]`, RGB, 0..1, satu gambar. **Seluruh** gambar diperkecil ke 172×172 tanpa dipotong (`prepare()` di
  `sbc/guardian/fight/detector.py`, dipakai juga saat melatih).
- Keluaran `prob`: float32 `[1,1]`, peluang "perkelahian" 0..1 (sigmoid sudah di dalam model).
- Ingatan antar-gambar: masukan `in_<nama>` dan keluaran `out_<nama>` berpasangan, bentuk dan tipe tetap. Mulai dari nol.
- 5 gambar per detik. Pemakai menemukan ingatannya dari nama, jadi jumlahnya bebas.

## 2. Proses model (`sbc/guardian/fight/`)
- `detector.py`: `prepare(jpeg) -> ndarray`, `FightDetector(cfg, base_dir)`, `.process(jpeg, t) -> {"prob": float, "warm": bool, "ms": float}`.
  `t` = detik monotonic gambar. Jeda > `gap_s` (1 s) mengosongkan ingatan. `warm` salah selama `warmup_s` (2 s) pertama; hasilnya tidak dipakai.
- `worker.py`: `FightWorker(WorkerClient)`, `process(jpeg, t)` mengembalikan dict yang sama. cv2 dan onnxruntime hanya ada di proses ini.

## 3. Pengaturan (`fight:` di `config.yaml`)
`model, fps 5, gap_s 1, warmup_s 2, threshold 0.5, need 3, window 5, window_s 30, clip_before_s 5, clip_after_s 5, hold_s 30, stop_c 68,
resume_c 64, nice 15, cpus [2, 3], threads 1`. Semua nilai awal.
Mode tersimpan di database (`fight_mode`): `mati` (bawaan), `vest`, `hp`, `gabungan`. `hp` dan `gabungan` menunggu P6, jadi belum bisa dipilih.

## 4. API dan status
- `GET /api/fight` (login) -> `{"mode": "mati", "modes": [{"id": "mati", "ok": true, "why": null}, ...]}`; `why` = sebab belum bisa dipilih.
- `PUT /api/fight` `{"mode": "vest"}` (pengelola) -> jawaban yang sama; mode yang belum bisa dipilih = 409 dengan `detail`.
- Status (`/api/status` dan WebSocket) bagian `fight`: `{"mode", "active": bool, "why": str|null, "prob", "fps", "ms"}`.
  `why` = kalimat untuk orang tua saat mode menyala tetapi deteksinya berhenti (panas, model belum ada, kamera mati).
- Event `fight` (tingkat 1). `distress` dari perkelahian: `data.cause = "fight"`, `data.with` = `scream`, `hr`, atau `weapon`.
- Event punya bidang `video`: `null` atau `"clips/YYYY-MM-DD/HHMMSS_<id>.mp4"`, disajikan di `/clips/...` setelah login, menyusul lewat `event_update`.

## 5. Data rekaman
Satu sesi = folder `dataset_raw/S###_.../`:
- `frames/000001.jpg ...` dan `meta.json` seperti sekarang.
- `times.csv`: `frame,t` (nomor gambar, detik sejak gambar pertama).
- `aksi.csv`: `jenis,mulai_s,selesai_s`, satu baris per aksi. Jenis perkelahian: `pukul`, `dorong`, `tarik`. Pembanding: `peluk`, `tos`, `bercanda`,
  `menari`, `olahraga`, `lari`, `kerumunan`, `tertutup`. Tanpa baris = tidak ada perkelahian.
- `meta.json` → `info`: `pemeran` (daftar nama samaran), `lokasi`, `cahaya`, `gerak`, `bagian` (`latih`, `ambang`, `uji`).
- `model/perkelahian/data.py`: `load_sessions(root) -> list[Session]`; `Session` punya `id, folder, frames: list[Path], t: list[float],
  actions: list[(jenis, mulai, selesai)], people: list[str], place: str, part: str`, dan `is_fight(t) -> bool`.
