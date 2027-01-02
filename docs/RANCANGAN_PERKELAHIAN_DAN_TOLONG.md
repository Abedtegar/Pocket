# Rancangan: deteksi perkelahian dan kata "tolong"

Status: **rancangan disetujui user 02-01-2027, belum ada kode.** Branch: `fitur-perkelahian`, dibuat dari `smart-vest` (`7ab7069`).
`smart-vest` adalah titik aman tanpa fitur ini. Angka bertanda (awal) adalah nilai mulai yang diatur setelah diukur.

## 1. Keputusan user

| Topik | Keputusan |
|---|---|
| Yang dideteksi | Perkelahian **orang lain di depan kamera**: memukul, mendorong atau menjatuhkan, menarik. Mencekik tidak termasuk |
| Sumber | Kamera yang sudah ada. Tidak ada komponen baru |
| Metode | Model video kecil (MoViNet-A0). YOLO satu kelas sebagai **pembanding**, diuji pada adegan yang sama. Yang lolos target yang dipasang |
| Sakelar | Fitur tambahan: **Mati / Vest / HP / Gabungan**, bawaan **Mati** |
| Gabungan | HP dulu, vest cadangan saat HP hilang, panas, atau baterainya rendah |
| Prioritas | Pisau dan gunting didahulukan. Saat vest panas, deteksi perkelahian berhenti lebih dulu dan dashboard memberi tahu |
| Alarm | Perkelahian saja = catatan. Menjadi alarm bila dalam 30 s ada teriakan atau tangisan, detak tinggi, atau kandidat benda tajam |
| Sirene | Alarm perkelahian memakai `distress`, jadi ikut membuka **panggilan darurat dengan sirene** di HP orang tua. Vest tetap diam |
| Bukti | Catatan: satu foto. Alarm: klip 10 s (5 sebelum, 5 sesudah), 7 hari, hanya di dashboard. Klip **tidak** dikirim ke Telegram |
| Data latih | Data publik untuk latihan awal, lalu adegan peran lewat kamera vest |
| Pemeran | Remaja dan dewasa dengan izin tertulis. Mulai 6–8 orang di 3 tempat; 2 orang dan 1 tempat hanya untuk uji |
| Target | ≥ 70% adegan terdeteksi dan ≤ 1 catatan salah per jam |
| Kata "tolong" | Mulai dari 5–8 orang untuk menguji alur dan mikrofon, lalu ±30 orang |

## 2. Batasan yang harus disebut apa adanya
- Serangan dari belakang atau samping anak **tidak terlihat**. Serangan langsung ke arah anak bukan sasaran dan tidak diukur.
- Kamera di dada bergoyang, dekat, dan bisa tertutup. Data publik umumnya dari kamera tetap, jadi hasilnya tidak bisa dianggap sama.
- Ketepatan pada perkelahian anak kecil belum terbukti selama pemerannya remaja dan dewasa.
- Fitur ini tidak menggantikan tombol darurat.

## 3. Kenapa model video, bukan YOLO saja

YOLO menilai satu gambar. Memukul, tos, berpelukan, dan bercanda bisa terlihat sama dalam satu gambar; yang membedakan adalah gerakannya.

| | MoViNet-A0 (utama) | YOLOv5n satu kelas (pembanding) |
|---|---|---|
| Masukan | 172×172, 5 gambar per detik, berurutan | 320×256, satu gambar, lalu saringan 3 dari 5 |
| Beban per gambar | ±54 MFLOPs (2,71 GFLOPs dibagi 50 gambar) | ±900 MFLOPs (perkiraan dari 4,5 GFLOPs pada 640×640) |
| Label | Per potongan video | Kotak di setiap gambar |
| Letak orang | Tidak diketahui | Diketahui |

FLOPs bukan waktu nyata: kecepatan dan panas di Orange Pi **harus diukur** (langkah P1).
YOLO pembanding adalah model terpisah. Kelas baru tidak digabung ke model pisau/gunting, karena mAP50 pisau pada data uji baru 0,367 dan
latihan ulang bisa menurunkannya.

Model hanya menjawab "perkelahian" atau "bukan". Jenis gerakan dicatat di data supaya hasil uji bisa dilaporkan per jenis.

## 4. Alur

```
kamera USB ─> frame terbaru ─┬─> YOLO pisau/gunting (tidak berubah)
                             ├─> penyangga RAM 5 s (hanya bila sakelar bukan Mati)
                             └─> 5 fps ─> model perkelahian di VEST atau HP ─> skor
skor tinggi ≥ 3 dari 5 detik terakhir (awal)
   ├─ tanpa tanda kedua dalam 30 s ─> `fight`    (tingkat 1: dashboard + foto)
   └─ dengan tanda kedua           ─> `distress` (tingkat 2: alarm + klip 10 s)
```

- Urutannya bebas: teriakan sebelum atau sesudah perkelahian sama-sama dihitung.
- Bila alarm lain sudah berbunyi dalam 30 s, perkelahian tetap menjadi catatan dan tidak membuat alarm kedua.
- `AlarmFusion` di `audio/monitor.py` sekarang hanya dimulai oleh teriakan dan hanya jalan saat ada suara. Logikanya harus dipindah ke
  tempat yang juga menerima hasil kamera, supaya perkelahian + detak tinggi tetap menjadi alarm saat mikrofon mati.

## 5. Sakelar dan tempat model dijalankan

| Pilihan | Vest | HP | Bila HP tidak ada |
|---|---|---|---|
| Mati | model tidak dimuat | tidak | – |
| Vest | menghitung | tidak | tidak berpengaruh |
| HP | tidak | menghitung | Deteksi berhenti, dashboard menulis "tidak aktif" beserta sebabnya |
| Gabungan | cadangan | menghitung | Vest mengambil alih |

- Hanya pengelola yang mengubahnya, disimpan di vest. Letaknya di menu Perangkat, dekat pengaturan bantuan YOLO.
- HP yang dipakai sama dengan pembantu YOLO, dengan batas baterai dan suhu yang sama (SMART_VEST.md 7.3). HP hanya membantu lewat hotspot.
- HP anak berhenti membantu selama panggilan darurat.
- Di vest, model berjalan di proses sendiri dengan prioritas di bawah YOLO. Proses utama tetap tidak mengimpor cv2 atau onnxruntime.
- Vest berhenti menghitung begitu rem termal mulai bekerja (68 °C) dan mulai lagi setelah suhu turun di bawahnya (awal).
- HP memakai ONNX Runtime yang sudah ada di APK. `/ws/assist` perlu jenis model dan jenis hasil baru; APK lama harus tetap bisa membantu YOLO.

## 6. Klip
- Gambar 5 s terakhir hanya ada di RAM, ±0,5–0,75 MB (perkiraan dari 100–150 KB/s), dan dibuang terus.
- Saat alarm, 5 s sebelum + 5 s sesudah dijadikan MP4 dengan `ffmpeg`, disimpan di `data/clips/`, dihapus bersama foto dan rekaman suara.
- Klip menyusul lewat `event_update`, jadi alarm tidak menunggu klip. Hanya bisa dibuka setelah login.
- Klip dibuat hanya untuk alarm yang berasal dari perkelahian. Foto alarm tetap masuk Telegram seperti alarm lain.

## 7. Data dan pengujian

**Lisensi dulu.** Ketentuan resmi RWF-2000 dan data sejenis belum ditemukan. Jangan dipakai melatih sebelum jelas, dan catat sumber serta izinnya.

**Adegan peran**
- Izin tertulis, gerakan pura-pura, matras untuk adegan jatuh, satu pendamping yang bisa menghentikan adegan.
- Direkam lewat kamera vest yang dipakai: diam, berjalan, dan berlari; jarak ±1–5 m; terang dan redup.
- Pembanding sama pentingnya: berpelukan, tos, bercanda, menari, olahraga, berlari, berkerumun, dan kamera tertutup.
- **Repo ini publik: video tidak boleh masuk git.** Folder rekaman di-ignore sebelum rekaman pertama dibuat.

**Uji**
- Data uji = 2 orang dan 1 tempat yang tidak pernah dipakai melatih atau memilih ambang.
- Adegan perkelahian: ≥ 50 (awal). Pada 70%, ketidakpastiannya masih sekitar ±13 poin.
- Catatan salah: ≥ 5 jam pemakaian biasa (awal), termasuk bermain dan olahraga.
- Kedua model diuji dengan rekaman yang sama. Dilaporkan per jenis gerakan dan per tempat.
- Bila tidak ada yang lolos target, sakelar tetap Mati dan hasilnya dilaporkan apa adanya.

## 8. Kata "tolong"
Kode, alat rekam, dan skrip latihnya sudah ada; caranya di `model/suara/README.md`.
1. Rekam 5–8 orang lewat mikrofon vest, sebagian di tempat ramai.
2. Periksa: suara tidak pecah, kata terdengar jelas, tidak tertutup gesekan kain. Bila buruk, perbaiki mikrofon atau casing dulu.
3. Jalankan `train_tolong.py` untuk membuktikan alurnya. **Angkanya belum boleh dilaporkan sebagai ketepatan.**
4. Lanjut ke ±30 orang termasuk anak-anak dengan izin orang tua. Target lama berlaku: dikenali ≥ 80%, salah kira ≤ 1%.

## 9. Langkah kerja

| Langkah | Isi | Selesai bila |
|---|---|---|
| P1 | Ubah MoViNet-A0 ke ONNX, ukur di Orange Pi bersama YOLO selama 20 menit | ≥ 5 gambar per detik, YOLO tidak melambat, suhu < 68 °C. **Gagal = pilihan Vest dan Gabungan ditinjau ulang** |
| P2 | Rekam percobaan "tolong" 5–8 orang | Bagian 8 langkah 1–3 |
| P3 | Cek lisensi, rekam adegan peran, susun data latih dan uji | Data uji terpisah per orang dan tempat |
| P4 | Latih MoViNet dan YOLO pembanding | Hasil bagian 7 tercatat di `MODELS.md` |
| P5 | Vest: proses model, `fight`, gabungan tanda, klip, sakelar, simulator | Unit test lulus, alur jalan dengan `fake_vest.py` |
| P6 | APK: model kedua di HP, mode HP dan Gabungan | Hasil HP sama dengan vest pada video yang sama |
| P7 | Uji di vest yang dipakai | Target bagian 7 tercapai |

P1 didahulukan karena menentukan apakah vest sanggup. P5 bisa dikerjakan dengan model tiruan tanpa menunggu P3–P4.

## 10. Kembali ke titik aman
- Cepat: sakelar Mati. Model tidak dimuat dan penyangga gambar tidak dibuat.
- Penuh: `git switch smart-vest`, restart guardian, pasang APK 1.0.6 lagi.
- Syarat untuk P5: perubahan database hanya menambah kolom, dan database dari branch ini harus tetap bisa dibuka program `smart-vest` (dicek dengan test).
- Branch ini digabung ke `smart-vest` hanya setelah disetujui user.

## 11. Keputusan terbuka

| Pertanyaan | Yang sudah diketahui |
|---|---|
| Alarm perkelahian ikut membuka panggilan darurat dan sirene? | `distress` sekarang selalu membukanya. Kalau tidak diinginkan, perkelahian perlu alarm sendiri tanpa panggilan. Putuskan sebelum P5 |
| Siapa pemeran dan perekam "tolong", dan kapan? | Belum ditentukan |

## 12. Sumber
- MoViNet: https://arxiv.org/abs/2103.11511 (A0: 172×172, 50 gambar pada 5 fps, 2,71 GFLOPs)
- RWF-2000: https://arxiv.org/abs/1911.05913
- MobileNetV2 + LSTM untuk kamera pengawas: https://pmc.ncbi.nlm.nih.gov/articles/PMC8950857 (akurasi sekitar 0,82)
- Video kamera badan polisi: https://arxiv.org/abs/2607.06468 (model besar masih kesulitan pada aksi berisiko tinggi)

Angka di atas dibaca dari ringkasan hasil pencarian, bukan dari makalah utuh. Baca makalahnya sebelum dikutip di laporan.
