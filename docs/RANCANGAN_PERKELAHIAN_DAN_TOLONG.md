# Rancangan: deteksi perkelahian dan kata "tolong"

Status: **rancangan disetujui user 02-01-2027, belum ada kode.** Diperiksa empat pemeriksa mandiri pada hari yang sama (bagian 13).
Branch: `fitur-perkelahian`, dibuat dari `smart-vest` (`7ab7069`).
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
| Yang menahan sirene | Hanya `panic`, `help_call`, dan `distress` dalam 30 s terakhir. Alarm detak atau benda tajam **tidak** menahan alarm perkelahian |
| Bukti | Catatan: satu foto. Alarm: klip 10 s (5 sebelum, 5 sesudah **perkelahiannya**), 7 hari, hanya di dashboard. Klip **tidak** dikirim ke Telegram |
| Calon klip | Ditahan di RAM paling lama 30 s, dibuang bila tidak menjadi alarm |
| Data latih | Data publik untuk latihan awal, lalu adegan peran lewat kamera vest |
| Pemeran | Remaja dan dewasa dengan izin tertulis. Mulai 6–8 orang di 3 tempat; 2 orang dan 1 tempat hanya untuk uji |
| Target | ≥ 70% adegan terdeteksi, ≤ 1 catatan salah per jam, dan ≤ 1 **sirene palsu** per hari. Tidak tercapai = sakelar tetap Mati |
| Kata "tolong" | Mulai dari 5–8 orang untuk menguji alur dan mikrofon, lalu ±30 orang |

## 2. Batasan yang harus disebut apa adanya
- Serangan dari belakang atau samping anak **tidak terlihat**. Serangan langsung ke arah anak bukan sasaran dan tidak diukur.
- Kamera di dada bergoyang, dekat, dan bisa tertutup. Data publik umumnya dari kamera tetap, jadi hasilnya tidak bisa dianggap sama.
- Ketepatan pada perkelahian anak kecil belum terbukti selama pemerannya remaja dan dewasa.
- Fitur ini tidak menggantikan tombol darurat.

## 3. Kenapa model video, bukan YOLO saja

YOLO menilai satu gambar. Memukul, tos, berpelukan, dan bercanda bisa terlihat sama dalam satu gambar; yang membedakan adalah gerakannya.

| | MoViNet-A0-Stream (utama) | YOLOv5n satu kelas (pembanding) |
|---|---|---|
| Masukan | 172×172, 5 gambar per detik, berurutan. Rata-rata ingatan dibatasi 25 gambar (5 s, awal): aslinya sejak model menyala, jadi makin lama makin tumpul | 320×256, satu gambar, lalu saringan 3 dari 5 |
| Beban per gambar | ±54 MFLOPs (2,71 GFLOPs dibagi 50 gambar) | ±900 MFLOPs (perkiraan dari 4,5 GFLOPs pada 640×640) |
| Label | Per potongan video | Kotak di setiap gambar |
| Letak orang | Tidak diketahui | Diketahui |

**Yang dipakai versi Stream**, yaitu model yang mengingat gambar sebelumnya. Hanya versi itu yang bebannya ±54 MFLOPs per gambar; versi biasa
menghitung ulang seluruh jendela (2,71 GFLOPs) setiap kali menilai. Ingatannya menjadi masukan dan keluaran ONNX, dan dikosongkan saat pindah
HP↔vest, sambungan putus, atau gambar terlambat > 1 s (awal). Setelah dikosongkan, hasil 2 s pertama (awal) tidak dipakai.

FLOPs (jumlah hitungan) bukan waktu nyata: kecepatan dan panas di Orange Pi **harus diukur** (langkah P1).
YOLO pembanding adalah model terpisah. Kelas baru tidak digabung ke model pisau/gunting, karena mAP50 pisau pada data uji baru 0,367 dan
latihan ulang bisa menurunkannya.

Model hanya menjawab "perkelahian" atau "bukan". Jenis gerakan dicatat di data supaya hasil uji bisa dilaporkan per jenis.

## 4. Alur

```
kamera USB ─> frame terbaru ─┬─> YOLO pisau/gunting (tidak berubah)
                             ├─> penyangga RAM 10 s (hanya bila sakelar bukan Mati)
                             └─> 5 fps ─> model perkelahian di VEST atau HP ─> satu skor per detik
skor di atas ambang pada ≥ 3 dari 5 detik terakhir (awal)
   ├─> langsung: `fight` (tingkat 1: dashboard + foto), calon klip ditahan 30 s
   └─> tanda kedua dalam 30 s, sebelum atau sesudahnya
         ─> `distress` (tingkat 2: alarm + panggilan darurat + klip 10 s)
```

- `fight` dicatat langsung, lalu `distress` menyusul sebagai kejadian kedua. Polanya sama dengan `scream` sekarang.
- Satu perkelahian = satu catatan: `fight` berikutnya paling cepat 60 s kemudian (awal). Hitungan "per jam" memakai aturan ini.
- **Yang menahan `distress` dari perkelahian hanya `panic`, `help_call`, dan `distress` lain.** Di kode sekarang `hr_high` dan `weapon` ikut
  menahan (`alarm_at` di `audio/monitor.py`), sehingga detak tinggi yang bertahan 10 s justru mematikan sirene. Aturan untuk teriakan tidak diubah.
- `AlarmFusion` di `audio/monitor.py` sekarang hanya dimulai oleh teriakan dan hanya jalan saat ada suara. Logikanya harus dipindah ke
  tempat yang juga menerima hasil kamera, supaya perkelahian + detak tinggi tetap menjadi alarm saat mikrofon mati.
- Tanda kedua sekarang mudah muncul saat bermain: detak cukup sesaat ≥ 120, dan benda tajam cukup satu gambar dengan keyakinan 0,25. Bila sirene
  palsu melebihi target, syarat inilah yang diperketat lebih dulu.
- `fight` masuk `NO_TELEGRAM` dan `SNAPSHOT_TYPES`. Teks `distress` di Telegram, dashboard, dan Otomasi sekarang berbunyi "Teriakan ..."; ubah
  supaya benar juga untuk perkelahian tanpa teriakan.
- Tanda yang menunggu dan calon klip hilang bila program dinyalakan ulang. Panggilan darurat tetap dilanjutkan seperti sekarang.

## 5. Sakelar dan tempat model dijalankan

| Pilihan | Vest | HP | Bila HP tidak ada |
|---|---|---|---|
| Mati | model tidak dimuat | tidak | – |
| Vest | menghitung | tidak | tidak berpengaruh |
| HP | tidak | menghitung | Deteksi berhenti, dashboard menulis "tidak aktif" beserta sebabnya |
| Gabungan | cadangan | menghitung | Vest mengambil alih |

- Hanya pengelola yang mengubahnya, disimpan di vest. Letaknya di menu Perangkat, dekat pengaturan bantuan YOLO.
- **Jalur gambar terpisah 5 fps.** Bantuan YOLO sekarang hanya 2, 3, atau 5 fps dengan satu gambar tertunda, jadi tidak bisa dipakai langsung.
- HP yang dipakai sama dengan pembantu YOLO, dengan batas baterai dan suhu yang sama (SMART_VEST.md 7.3). HP hanya membantu lewat hotspot.
- HP anak berhenti membantu selama panggilan darurat.
- Di vest, model berjalan di proses sendiri dengan prioritas di bawah YOLO. Proses utama tetap tidak mengimpor cv2 atau onnxruntime.
- Vest berhenti menghitung mulai 68 °C dan mulai lagi di ≤ 64 °C (awal). Jeda ini mencegah deteksi nyala-mati berulang.
- HP memakai ONNX Runtime yang sudah ada di APK. APK lama harus tetap bisa membantu YOLO: `hello` hanya **ditambah** bidang `fight` (hash, ukuran),
  APK baru menyatakan kemampuannya di `ready`, dan gambar perkelahian hanya dikirim ke APK yang menyatakannya. Jenis pesan baru akan dibaca
  APK lama sebagai `hello` atau frame YOLO dan memutus bantuannya. Nama file model kedua jangan berawalan `yolo-`, karena file itu dihapus
  saat model YOLO diunduh ulang.
- Hasil HP yang selalu "bukan" tidak ketahuan, karena vest tidak ikut menghitung. Di mode Gabungan vest mencocokkan secara berkala; jedanya
  ditentukan setelah P1.

## 6. Klip
- "5 sebelum, 5 sesudah" dihitung dari **awal perkelahian** (detik pertama skornya tinggi), bukan dari alarm.
- Penyangga RAM 10 s: 5 s sebelum kejadian ditambah waktu saringan "3 dari 5 detik". Ukurannya ±1–1,5 MB (perkiraan dari 100–150 KB/s).
- Begitu `fight` tercatat, potongannya dilengkapi sampai 5 s sesudah awal perkelahian, lalu ditahan sebagai calon klip (±1–1,5 MB lagi) paling lama 30 s sejak perkelahiannya terakhir terlihat. Hanya calon terbaru yang disimpan di RAM.
- Perkelahian yang masih terlihat memakai calon klip yang sama. Tidak terlihat 10 s (awal) lalu muncul lagi = kejadian baru. Jeda 60 s hanya menahan catatan `fight`, tidak menahan alarmnya.
- Menjadi alarm: dijadikan MP4 dengan `ffmpeg`, disimpan di `data/clips/`, dihapus bersama foto dan rekaman suara setelah 7 hari. Tidak menjadi
  alarm: dibuang, tidak pernah ditulis ke kartu SD.
- Klip menyusul lewat `event_update`, jadi alarm tidak menunggu klip. Hanya bisa dibuka setelah login.
- Klip dibuat hanya untuk alarm yang melibatkan perkelahian. Bila panggilan darurat lain sudah menyala lebih dulu (misalnya teriakan + detak tinggi
  sebelum saringan perkelahian selesai), tidak ada alarm kedua, tetapi klipnya dilampirkan ke panggilan itu. Foto alarm tetap masuk Telegram seperti alarm lain.
- **Rekaman suara** alarm tetap dikirim ke Telegram dan tidak terhapus di sana (`mic.telegram`), karena itu aturan semua alarm.

## 7. Data dan pengujian

**Lisensi dulu.** RWF-2000: README resminya membatasi pengubahan, penyebaran ulang, dan pemakaian komersial tanpa izin SMIIP Lab, dan videonya
tidak lagi diunduhkan di sana. Minta izin atau cari sumber cadangan, lalu catat sumber dan izinnya. Salinan di situs lain bukan izin.

**Adegan peran**
- Izin tertulis (ditambah izin wali untuk yang di bawah umur), gerakan pura-pura, matras untuk adegan jatuh, satu pendamping yang bisa
  menghentikan adegan.
- Direkam lewat kamera vest yang dipakai: diam, berjalan, dan berlari; jarak ±1–5 m; terang dan redup.
- Pembanding sama pentingnya: berpelukan, tos, bercanda, menari, olahraga, berlari, berkerumun, dan kamera tertutup.
- `recorder.py` bisa dipakai, tetapi perlu tambahan sebelum rekaman pertama: waktu tiap gambar, jenis gerakan, pemeran, tempat, awal dan akhir aksi.
- **Repo ini publik: video tidak boleh masuk git.** `dataset_raw/` sudah di-ignore; folder lain di-ignore dulu sebelum dipakai.

**Pembagian orang** (awal, dari 6–8 orang): 2 orang + 1 tempat hanya untuk uji, 1 orang untuk memilih ambang, sisanya untuk melatih.

**Uji**
- Satu adegan dihitung terdeteksi bila `fight` muncul antara awal aksi dan 5 s setelah aksi selesai (awal).
- Adegan perkelahian: ≥ 50 (awal). Pada 70% ketidakpastiannya ±13 poin bila adegannya saling bebas. Karena hanya 2 orang dan 1 tempat,
  ketidakpastian nyatanya lebih besar; sebutkan itu di laporan.
- Catatan salah: **≥ 10,5 jam dengan paling banyak 5 salah**, atau ≥ 4,7 jam dengan paling banyak 1, atau ≥ 3 jam tanpa salah. Itu yang membuktikan
  ≤ 1 per jam dengan keyakinan 95%. Lima salah dalam 5 jam belum cukup: laju sebenarnya bisa sampai 2,1 per jam.
- Sirene palsu: 1 hari = 8 jam dipakai (awal), dengan suara dan band menyala, termasuk bermain dan olahraga. Bukti 95% untuk ≤ 1 per hari
  butuh 3 hari tanpa sirene palsu, atau ±5 hari dengan paling banyak 1. Uji yang lebih pendek ditulis sebagai perkiraan.
- Rekaman pemakaian biasa hanya di tempat yang semua orangnya sudah memberi izin.
- Kedua model diuji dengan rekaman yang sama. Dilaporkan per jenis gerakan dan per tempat.
- Bila tidak ada yang lolos target, sakelar tetap Mati dan hasilnya dilaporkan apa adanya.

## 8. Kata "tolong"
Kode, alat rekam, dan skrip latihnya sudah ada; caranya di `model/suara/README.md`.
1. Rekam 5–8 orang lewat mikrofon vest, sebagian di tempat ramai.
2. Periksa: suara tidak pecah, kata terdengar jelas, tidak tertutup gesekan kain. Bila buruk, perbaiki mikrofon atau casing dulu.
3. Jalankan `train_tolong.py` untuk membuktikan alurnya. **Angkanya belum boleh dilaporkan sebagai ketepatan.**
   **Jangan salin `tolong.onnx` hasil percobaan ke vest**: `help_call` langsung aktif dan membunyikan sirene.
4. Lanjut ke ±30 orang termasuk anak-anak dengan izin orang tua. Target lama berlaku: dikenali ≥ 80%, salah kira ≤ 1%.
   "Salah kira" dihitung per potongan suara, bukan per jam, jadi alarm palsu `help_call` per jam diukur juga.

## 9. Langkah kerja

| Langkah | Isi | Selesai bila |
|---|---|---|
| P1 | Ekspor MoViNet-A0-Stream ke ONNX. Di Orange Pi, dalam casing, dengan deteksi suara menyala: ukur YOLO 3 fps saja 20 menit (dasar), lalu YOLO + MoViNet 20 menit. Catat waktu hitung, RAM, suhu, dan persen waktu model aktif | ≥ 5 gambar per detik, waktu hitung YOLO naik ≤ 10% (awal), RAM tidak habis, suhu < 68 °C. Bila dasarnya saja sudah ≥ 68 °C, selesaikan pendinginan dulu. **Gagal = pilihan Vest dan Gabungan ditinjau ulang** |
| P1b | Rekam 2–3 orang dewasa lewat kamera vest sambil berjalan | Orang yang menonton rekamannya bisa membedakan berkelahi dan bercanda. Gagal = fitur ditinjau ulang sebelum mengumpulkan data |
| P2 | Rekam percobaan "tolong" 5–8 orang | Bagian 8 langkah 1–3 |
| P3 | Cek lisensi, rekam adegan peran, susun data latih dan uji | Data uji terpisah per orang dan tempat |
| P4 | Latih MoViNet dan YOLO pembanding | Hasil bagian 7 tercatat di `MODELS.md` |
| P5 | Vest: proses model, `fight`, gabungan tanda, klip, sakelar, simulator | Unit test lulus, alur jalan dengan `fake_vest.py` (perbaiki dulu supaya video diputar sesuai waktunya; sekarang gerakannya bisa melambat) |
| P6 | APK: model kedua di HP, mode HP dan Gabungan | Hasil HP sama dengan vest pada video yang sama |
| P7 | Uji di vest yang dipakai | Target bagian 7 tercapai |

P1 dan P1b didahulukan karena menentukan apakah fitur ini mungkin. P5 bisa dicoba dengan model tiruan, tetapi P6 menunggu P4 lolos. Mode Gabungan
dikerjakan terakhir.

## 10. Kembali ke titik aman
- Cepat: sakelar Mati. Model tidak dimuat dan penyangga gambar tidak dibuat.
- Penuh, berurutan:
  1. Hapus aturan Otomasi yang memakai `fight`. Program lama menolaknya dan mengembalikan **semua** aturan kustom ke bawaan.
  2. `git switch smart-vest`, restart guardian.
  3. Hapus `sbc/data/clips/`. Program lama tidak membersihkan folder itu, jadi klipnya tidak ikut terhapus setelah 7 hari.
  4. Copot APK baru sebelum memasang 1.0.6, karena Android menolak versi yang lebih rendah. HP kemungkinan perlu login atau dipasangkan lagi.
- Syarat untuk P5: perubahan database hanya menambah kolom, dan database dari branch ini harus tetap bisa dibuka program `smart-vest` (dicek dengan test).
- Branch ini digabung ke `smart-vest` hanya setelah disetujui user.

## 11. Keputusan terbuka

| Pertanyaan | Yang sudah diketahui |
|---|---|
| Siapa pemeran dan perekam "tolong", dan kapan? | Belum ditentukan |
| Mode HP tetap jalan saat bantuan YOLO dimatikan di HP itu? | Di kode sekarang pengaturan itu menghentikan semua bantuan HP. Putuskan sebelum P6 |
| Data publik pengganti RWF-2000? | Belum dicari. Putuskan di P3 |

## 12. Sumber
- MoViNet: https://arxiv.org/abs/2103.11511 (A0: 172×172, 50 gambar pada 5 fps, 2,71 GFLOPs)
- RWF-2000: https://arxiv.org/abs/1911.05913, ketentuan: https://github.com/mchengny/RWF2000-Video-Database-for-Violence-Detection
- MobileNetV2 + LSTM untuk kamera pengawas: https://pmc.ncbi.nlm.nih.gov/articles/PMC8950857 (akurasi sekitar 0,82)
- Video kamera badan polisi: https://arxiv.org/abs/2607.06468 (model besar masih kesulitan pada aksi berisiko tinggi)

Angka di atas dibaca dari ringkasan hasil pencarian, bukan dari makalah utuh. Baca makalahnya sebelum dikutip di laporan.

## 13. Hasil pemeriksaan (02-01-2027)
Empat pemeriksa tanpa riwayat obrolan: arsitek skeptis, pembaca baru, kritikus rancangan, dan pelaksana. Hanya dokumen dan kode yang dibaca; tidak ada
yang dijalankan di perangkat.

| Penghambat | Penyelesaian (dipilih user) |
|---|---|
| Klip bisa tidak memuat perkelahiannya, karena tanda kedua boleh datang 30 s kemudian | Calon klip ditahan 30 s (bagian 6) |
| Alarm detak atau benda tajam menahan sirene perkelahian | Hanya panggilan darurat yang menahan (bagian 4) |
| Sirene palsu tidak punya batas | ≤ 1 per hari (bagian 7) |
