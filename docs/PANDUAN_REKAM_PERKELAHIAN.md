# Panduan merekam adegan perkelahian dan kata "tolong"

Untuk siapa pun yang membantu merekam. Urutannya: **P1b** (percobaan kecil), **P2** (kata "tolong"), lalu **P3** (rekaman sebenarnya).
Jangan mulai P3 sebelum P1b lulus. Bertanda *(anjuran)* = perkiraan awal kami, bukan angka dari penelitian.

## 1. Keselamatan, dibaca keras-keras sebelum mulai
- Semua gerakan **pura-pura**. Pukulan berhenti sebelum kena. Dorongan dan tarikan pelan.
- Adegan jatuh hanya di atas **matras**. Lantai bersih dari kursi, kaca, dan batu.
- Kata berhenti: **"STOP"**. Siapa pun boleh mengucapkannya, dan semua langsung berhenti.
- Satu **pendamping** tidak ikut berperan. Tugasnya hanya mengawasi dan menghentikan adegan. Untuk pemeran di bawah umur, pendampingnya orang dewasa.
- Jangan memakai pisau, gunting, atau benda mirip senjata. Mencekik tidak diperankan.
- Siapa pun boleh berhenti kapan saja tanpa memberi alasan.
- Selama merekam, **deteksi pisau dan gunting di vest berhenti**. Jangan mengandalkan vest sebagai pengaman saat itu.

## 2. Izin dan privasi
- Pemeran remaja atau dewasa. Semua menandatangani formulir di bagian 7. Di bawah umur: walinya juga.
- Rekam hanya di tempat yang semua orangnya sudah memberi izin. Orang lewat masuk gambar = berhenti dulu.
- Pakai **nama samaran** (`remaja1`, `dewasa2`), di alat rekam maupun nama file. Daftar nama aslinya di kertas, disimpan terpisah.
- **Repo ini publik. Rekaman tidak boleh masuk git**, grup chat, atau media sosial. `sbc/dataset_raw/` dan `model/perkelahian/work/` sudah
  di-ignore; jangan memaksanya dengan `git add -f`.
- `meta.json` tiap sesi juga menyimpan lokasi GPS saat merekam. Itu alasan lain untuk tidak membagikannya.
- Bila seseorang menarik izinnya, hapus semua sesi yang memuat nama samarannya, termasuk salinan di laptop dan klipnya.

## 3. P1b: percobaan kecil (±10 menit merekam)

**Pertanyaannya hanya satu:** dari video kamera dada, bisakah *orang* membedakan berkelahi dan bercanda? Kalau orang saja tidak bisa, model juga sulit
diharapkan bisa.

**Yang dibawa:** vest terisi penuh dengan kamera terpasang seperti dipakai sehari-hari, laptop atau HP untuk menjalankan alat, matras, formulir izin,
2–3 pemeran dewasa, 1 pemakai vest, 1 operator, 1 pendamping.

**Langkah**
1. Nyalakan vest. Buka dashboard, pastikan gambar kamera tampil, tegak, dan tidak tertutup baju.
2. Operator masuk ke vest lewat SSH, lalu:
   ```bash
   cd sbc && .venv/bin/python tools/record_fight.py --percobaan --pemeran dewasa1 dewasa2 --lokasi halaman
   ```
3. Alat menampilkan adegan berikutnya. Operator membacakannya. Semua siap: tekan **Enter**.
4. Hitungan 3, 2, 1, **MULAI**: pemeran bergerak ±6 detik. Aksi selesai: operator tekan **Enter** lagi, semua diam sebentar.
5. Ulangi sampai habis. `l` = lewati, `u` = ulangi, `q` = selesai. Bila operator ikut sibuk, tambahkan `--otomatis`.

**Daftar adegan:** 18 adegan, diacak oleh alat. Setiap gerakan direkam saat pemakai vest diam, berjalan, dan berlari, pada jarak 2 m atau 4 m.

| Perkelahian (pura-pura) | Bukan perkelahian |
|---|---|
| memukul, mendorong, menarik | bercanda, berpelukan, tos |

**Menilai rekamannya**
1. Buat klip bisu (ganti `S001` dengan nomor sesi yang ditampilkan alat):
   ```bash
   .venv/bin/python tools/record_fight.py --klip S001
   ```
   Hasilnya di `model/perkelahian/work/klip/S001/`. **Jangan perlihatkan `kunci.csv`.**
2. Minta 3 orang yang **tidak ikut merekam** menonton sendiri-sendiri. Setiap klip diputar sekali, lalu ia menulis "berkelahi" atau "bukan".
3. Cocokkan dengan `kunci.csv`.

**Lulus *(anjuran)*:** setiap penonton benar paling sedikit **15 dari 18** (bila ada yang diulang: 5 dari setiap 6 klip). Menebak asal rata-rata hanya benar 9.
- Gagal karena gambar gelap, buram, atau terpotong: perbaiki posisi atau pengaturan kamera, lalu ulangi P1b.
- Gagal hanya saat berlari: catat sebagai batas fitur, lalu bicarakan sebelum lanjut.
- Gambarnya jelas tetapi tetap salah tebak: fitur ditinjau ulang. Jangan lanjut ke P3.

Rekaman P1b masuk bagian `latih`. Jadi **orang dan tempat P1b tidak boleh dipakai sebagai data uji**.

## 4. P2: kata "tolong" (5–8 orang)
Cara lengkapnya di `model/suara/README.md`. Ringkasnya, ±3 menit per orang, sebagian di tempat ramai:
```bash
cd sbc && .venv/bin/python tools/record_voice.py --orang remaja1
```
- Dengarkan beberapa rekaman: suaranya tidak pecah, katanya jelas, tidak tertutup gesekan kain. Bila buruk, perbaiki mikrofon atau casing dulu.
- Latih untuk membuktikan alurnya jalan. Angkanya **belum boleh dilaporkan sebagai ketepatan**, karena orangnya terlalu sedikit.
- **Jangan menyalin `tolong.onnx` hasil percobaan ke vest.** Begitu ada di sana, ia langsung aktif dan bisa membunyikan sirene palsu di HP orang tua.
- Beri tahu orang sekitar sebelum ada yang berteriak "tolong".

## 5. P3: rekaman sebenarnya (setelah P1b lulus)

**Pembagian orang dan tempat** (8 orang, 3 tempat). Tentukan sebelum merekam, dan jangan ditukar.

| Bagian | Orang | Tempat | Sesi adegan *(anjuran)* |
|---|---|---|---|
| `latih` | remaja1–remaja5 (atau yang dari P1b) | A dan B | 6: pasangan berganti, terang dan redup |
| `ambang` | remaja6, berpasangan dengan dewasa1 yang tidak ikut melatih | A atau B | 2 |
| `uji` | remaja7 dan remaja8, **tidak pernah** di bagian lain | C, **tidak pernah** di bagian lain | 3: terang dan redup |

Hanya ada 7 orang? Kurangi `latih`, jangan `uji`. Alat pembaca data menolak bila orang atau tempat `uji` muncul di bagian lain.

```bash
.venv/bin/python tools/record_fight.py --bagian uji --pemeran remaja7 remaja8 --lokasi lapangan --cahaya redup
```
- Satu sesi = 34 adegan (18 perkelahian, 16 pembanding), ±15 menit bila lancar. Sediakan ±30 menit dengan istirahat.
- Pembandingnya: berpelukan, tos, bercanda, menari, olahraga, berlari, berkerumun, dan kamera tertutup.
- 11 sesi berarti ±3 jam merekam, sekitar 6 jam dengan persiapan dan istirahat. Bagi ke beberapa hari.
- 3 sesi `uji` = 54 adegan perkelahian. Rancangan meminta paling sedikit 50.
- Tulis nama tempat selalu sama. Rekaman berhenti sendiri setelah 30 menit atau saat kartu SD hampir penuh.

**Rekaman biasa untuk menghitung catatan salah.** Vest dipakai bermain, berolahraga, dan berjalan tanpa ada perkelahian:
```bash
.venv/bin/python tools/record_fight.py --bagian uji --pemeran remaja7 remaja8 --lokasi lapangan --biasa 60
```
- Butuh **paling sedikit 3 jam** bila tanpa salah sama sekali, atau 10,5 jam bila ada 5 salah (hitungan statistik di rancangan bagian 7).
- Rekam juga ±1 jam untuk `ambang`, dengan orang dan tempat `ambang`.
- Satu jam memakan ±0,5 GB (perkiraan). Pindahkan ke laptop secara berkala. Jangan mengosongkan `dataset_raw/` seluruhnya selama merekam
  masih berlanjut, karena nomor sesinya akan mulai lagi dari S001.
- Bila ternyata ada perkelahian sungguhan atau main pukul-pukulan, hapus sesinya atau tambahkan waktunya ke `aksi.csv`.

## 6. Setelah merekam
```bash
python model/perkelahian/data.py sbc/dataset_raw            # isi tiap sesi, dan menolak data yang bocor
python model/perkelahian/evaluasi.py skor.csv --data sbc/dataset_raw   # setelah model ada
```
Setiap sesi berisi gambar, `times.csv` (waktu gambar), `aksi.csv` (awal dan akhir aksi), dan `meta.json`. Bila waktu di `aksi.csv` salah, betulkan di
file itu. Jangan menghapus barisnya kalau gerakannya memang terekam.
Alat rekam berhenti sendiri bila kamera putus. Aksi yang tidak punya gambar sama sekali ditolak saat dibaca: hapus baris itu.

## 7. Formulir izin (cetak, satu per orang)

> **Izin merekam untuk proyek GUIDEO**
>
> Saya bersedia direkam (gambar: ya / tidak, suara: ya / tidak) saat memerankan adegan pura-pura atau mengucapkan kata "tolong".
> Saya mengerti bahwa:
> - rekaman dipakai untuk melatih dan menguji alat pendeteksi bahaya, dan tidak disebarkan;
> - nama asli saya tidak ditulis di rekaman;
> - gerakannya pura-pura, dan saya boleh berhenti kapan saja dengan berkata "STOP";
> - saya boleh meminta rekaman saya dihapus kapan saja. Model yang sudah telanjur dilatih tidak bisa dihapus sebagian.
>
> Rekaman disimpan oleh: ______________________ dan dihapus paling lambat tanggal: ______________
>
> Nama: ______________________  Umur: ____  Nama samaran: ______________
>
> Tanda tangan: ______________________  Tanggal: ______________
>
> **Untuk yang berumur di bawah 18 tahun, diisi wali:**
> Saya wali dari nama di atas, sudah membaca isi formulir ini, dan mengizinkannya ikut.
>
> Nama wali: ______________________  Hubungan: ______________  Nomor telepon: ______________
>
> Tanda tangan: ______________________  Tanggal: ______________

Formulir ini contoh sederhana, bukan nasihat hukum. Bila merekam di sekolah, minta izin sekolah juga.
