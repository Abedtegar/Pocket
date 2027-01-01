# Rancangan: lokasi dari HP anak dan deteksi suara

Status: **kode S1–S4 jadi, belum diuji di perangkat** (01-01-2027). Model "tolong" menunggu rekaman. Angka bertanda (awal) adalah nilai mulai yang bisa diatur di
`config.yaml` dan harus disesuaikan setelah uji di perangkat. Keputusan lanjutan ada di bagian 6.

## 1. Keputusan user (01-01-2027)

| Hal | Keputusan |
|---|---|
| Sumber lokasi | HP anak didahulukan selama dekat vest. Selain itu GPS vest |
| Penanda "dekat" | Kode BLE dari vest **atau** HP tersambung ke hotspot GUIDEO. Cadangan: band yang memancarkan kode |
| Akurasi buruk | HP lebih buruk dari ±100 m dan GPS vest punya sinyal → pakai GPS vest |
| Peran HP | Pilihan di Pengaturan aplikasi: **HP orang tua** atau **HP anak**. HP anak hanya mengirim lokasi |
| Mikrofon | Mikrofon bawaan XIAO ESP32S3 Sense, lewat kabel USB kamera |
| Dengar langsung | Dipakai. Bergantian dengan speaker. Vest berbunyi pendek saat mulai didengarkan |
| Rekaman | ±10 detik sebelum dan sesudah alarm, dihapus setelah 7 hari. Tidak merekam terus-menerus |
| Deteksi | Teriakan dan tangisan dulu (model siap pakai). "Tolong" menyusul, dilatih dari rekaman ±30 orang |
| Tingkat | Tabel di bagian 4.4 |

## 2. Gambaran

```
HP anak ── lokasi + kode BLE ──(hotspot, atau data seluler lewat Tailscale)──┐
   ▲ kode BLE berganti tiap menit                                            ▼
   └──────────────────────────────────────────────────────── Orange Pi: pilih lokasi ─┐
                                                                                      ├─ event, zona, peta
XIAO ── video + suara ──USB──> penyangga 10 s di RAM ─┬─ saringan + AI (proses terpisah) ┘
                                                      ├─ dengar langsung (HP orang tua)
                                                      └─ rekaman alarm (data/audio/)
```

Vest tetap pusat keputusan. Tanpa HP anak, tanpa mikrofon, atau tanpa model suara, fitur lain tetap jalan seperti sekarang.

## 3. Lokasi dari HP anak

### 3.1 Peran HP
| | HP orang tua | HP anak |
|---|---|---|
| Tampilan | Dashboard seperti sekarang | Layar status: dekat/jauh dari vest, lokasi aktif, izin yang kurang, dan **tombol darurat** |
| Alarm, suara, pengaturan, zona | Ya | Tidak |
| Mengirim lokasi | Tidak | Ya, hanya saat dekat vest |
| Ganti peran | Langsung | Perlu password dashboard |

- Mengaktifkan: Pengaturan → Peran HP → HP anak → password dashboard. Vest memberi **token khusus**, lalu sesi login
  orang tua dihapus dari HP itu.
- Token hanya berlaku untuk `/api/child/location` dan `/api/child/panic`. Pembatasan dilakukan di vest, jadi mengutak-atik aplikasi tidak
  membuka dashboard. Vest hanya menyimpan hash token.
- Satu HP anak aktif. Mengaktifkan HP baru mencabut yang lama. Orang tua juga bisa melepasnya dari dashboard.
- Pemasangan lama tanpa pilihan dianggap HP orang tua.

### 3.2 Penanda dekat: kode BLE
- Vest memancarkan paket BLE yang tidak bisa disambung: data pabrikan `0xFFFF` + `GUIDEO` + 8 byte kode. Bukan data layanan
  ber-UUID 128-bit, karena saringan pemindai di sebagian HP Android tidak mengenalinya.
- Kode **acak**, berganti tiap 60 s (`child.code_s`), jadi tidak bergantung pada jam dan tidak ada rahasia yang disimpan. HP
  hanya mengirim balik kode yang didengar, lalu vest mencocokkannya dengan kode sekarang dan 2 sebelumnya.
- Karena kode berganti, orang lain hanya bisa tahu "ada vest GUIDEO", bukan vest yang mana. Ini hanya benar bila alamat
  Bluetooth-nya juga berganti, jadi **harus dicek** dengan aplikasi pemindai BLE.
- Hotspot: dianggap dekat bila permintaan masuk lewat HTTPS lokal (`api/tls.py`, hanya di `192.168.60.1`). Jangan memakai
  alamat IP dari port 8000: di sana `X-Forwarded-For` dipercaya dari siapa saja, jadi bisa dipalsukan.
- **Cadangan** bila Bluetooth Orange Pi tidak sanggup memancar sambil tersambung ke band: band yang memancarkan. Ini
  mengubah firmware band, karena sekarang band berhenti memancar begitu tersambung ke vest.

### 3.3 Pengiriman
`POST /api/child/location`, header `Authorization: Bearer <token>`:
```json
{"lat": -7.28, "lon": 112.79, "acc_m": 12, "age_s": 2, "code": "9f3c…", "battery": 64}
```
- `age_s` = umur lokasi menurut HP, supaya jam HP yang salah tidak berpengaruh.
- Jalurnya selalu otomatis: hotspot bila ada, selain itu **data seluler HP anak** lewat Tailscale. Tanpa keduanya, vest
  memakai GPS sendiri.
- Setiap 10 s saat bergerak, 20 s saat diam (awal). Perkiraan kuota di bawah 1 MB per jam.
- Saat jauh dari vest, HP **tidak mengirim lokasi**, hanya tanda hidup tiap 120 s supaya dashboard bisa membedakan "HP tidak di
  dekat vest" dari "HP mati".
- Android: layanan latar depan jenis lokasi dengan notifikasi tetap, izin lokasi "Sepanjang waktu" (agar jalan setelah
  HP di-restart), izin Perangkat di sekitar (Bluetooth), dan pengecualian baterai. Pemindaian BLE yang lama dibatasi
  Android, jadi dimulai ulang berkala.

### 3.4 Pemilihan di vest
Dievaluasi setiap detik, urut dari atas:

| Syarat | Lokasi | `loc_src` |
|---|---|---|
| HP dekat, umur ≤ 45 s, akurasi ≤ 100 m | HP | `phone` |
| GPS vest punya fix ≤ 30 s | GPS vest | `gps` |
| HP dekat, umur ≤ 45 s, akurasi > 100 m | HP, dengan lingkaran akurasi | `phone` |
| Tidak ada | Lokasi terakhir dari sumber mana pun | `last_known` |

- "Dekat" hilang setelah 60 s tanpa kode sah atau hotspot (awal). Untuk kembali ke HP perlu 2 laporan berturut-turut,
  supaya tidak bolak-balik.
- GPS vest **tetap menyala**, jadi perpindahan tidak menunggu sinyal satelit.
- **Zona:** lokasi dengan akurasi > 100 m tidak memicu alarm zona. Setelah sumber berganti, zona baru diperiksa setelah
  2 titik dari sumber yang sama.
- `gps_lost` hanya muncul bila **kedua** sumber hilang.
- Implementasi: pembaca GPS menulis ke state `gps_vest`, laporan HP ke `gps_phone`, dan pemilih menulis hasilnya ke `gps`.
  Dengan begitu rules, event, Telegram, dan peta tidak perlu diubah selain label sumber.
- `gps_track` ditambah kolom `src` dan `acc_m`. Dashboard menampilkan "Sumber: HP anak / GPS vest / terakhir".

## 4. Mikrofon

### 4.1 Kontrak USB (tambahan `SMART_VEST.md` bagian 3)
| Jenis | Arah | Isi |
|---|---|---|
| `05` audio | XIAO → Pi | u32 nomor sampel pertama + 512 sampel PCM16 mono 16 kHz (32 ms) |
| `11` cmd | Pi → XIAO | tambahan `{"mic": bool}` |
| `02` status | XIAO → Pi | tambahan `mic_ok`, `mic_dropped` |

- ±33 KB/s, ditambah video yang diperkirakan 100–150 KB/s. **Ukur** fps dan `dropped` setelah mikrofon menyala.
- XIAO diam sampai menerima `{"mic": true}`, jadi firmware baru aman dipakai dengan program vest lama (jenis `05` tidak
  dikenalnya dan dianggap paket rusak).
- Nomor sampel dipakai untuk mengisi celah dengan hening, supaya waktu rekaman tidak bergeser.
- Satu frame bisa menahan kabel sampai 300 ms (`USB_SEND_TIMEOUT_MS`), jadi XIAO menyangga suara ±0,5 s di PSRAM.
- Pin mikrofon PDM: CLK 42, DATA 41. Tidak dipakai kamera (`camera_pins.h`).

### 4.2 Dengar langsung
- `/ws/listen`, hanya HP orang tua yang login, satu pendengar, maksimal 5 menit per sesi (awal).
- Lokal: PCM 16 kHz. Internet: µ-law 8 kHz, ±29 MB per jam, sekitar seperempat dari PCM (±115 MB per jam).
- Vest berbunyi pendek saat sesi mulai. Selama speaker berbunyi atau orang tua bicara, suara mikrofon dikirim sebagai
  hening, ditambah 0,3 s sesudahnya (awal).

### 4.3 Rekaman alarm
- 10 detik terakhir selalu ada di **RAM** saja dan terus ditimpa. Baru ditulis ke disk bila ada event tingkat ≥ 2 atau
  event suara.
- Hasil: 10 s sebelum + 10 s sesudah, Opus lewat `ffmpeg`, perkiraan ±60 KB, di `data/audio/<tanggal>/<id event>.ogg`.
  Hanya bisa diunduh setelah login.
- Event dan notifikasi dikirim **langsung**, tidak menunggu rekaman. Rekaman menyusul ±10 s kemudian.
- Bunyi alarm dari speaker ikut terekam di bagian "sesudah". Yang diabaikan saat speaker berbunyi hanya deteksinya.
- Dihapus bersama snapshot setelah `storage.retention_days` (sekarang 7).

### 4.4 Deteksi
```
1. Saringan : ≥ 10 dB ("ramai": 15 dB) di atas suara sekitar selama ≥ 200 ms
2. Model AI : potongan ±1 s, tiap ±0,5 s, hanya setelah lolos saringan
3. Pastikan : ≥ 2 dari 3 potongan                                                       (awal)
4. Putuskan : tabel di bawah
```

| Yang terdengar | Event | Tingkat | Akibat |
|---|---|---|---|
| "Tolong" dengan suara biasa | tidak ada | – | Diabaikan |
| Teriakan atau tangisan | `scream` | 1 | Tampil di dashboard + rekaman. Tanpa Telegram, tanpa pop-up |
| "Tolong" diteriakkan ≥ 2 kali dalam 5 s (awal) | `help_call` | 2 | Alarm: pop-up, notifikasi HP, Telegram |
| Teriakan + detak tinggi atau benda tajam dalam 30 s (awal) | `distress` | 2 | Alarm: pop-up, notifikasi HP, Telegram |

- Gunanya `distress` adalah **lebih cepat**: detak di atas `high_bpm` cukup data terbaru (tanpa menunggu `sustain_s`), dan
  benda tajam cukup berupa kandidat yang belum lolos saringan 3 dari 5. Bila `hr_high` atau `weapon` sudah beralarm,
  teriakan dicatat pada event itu dan tidak membuat alarm kedua.
- Saringan memakai selisih terhadap suara sekitar, bukan angka tetap, sehingga menyesuaikan di tempat ramai.
- Sensitivitas di dashboard: **Normal / Ramai / Mati**. "Ramai" menaikkan ambang saringan dan keyakinan model.
- Berjalan di proses sendiri dengan prioritas rendah (pola `vision/worker.py`), jadi web tidak terganggu dan model tidak
  dimuat di proses utama. Saat CPU panas, deteksi suara tetap jalan karena lebih ringan daripada YOLO.

**Model teriakan:** YAMNet, dilatih pada AudioSet. Kelas yang dipakai: Screaming, Shout, Yell, Children shouting,
Crying/sobbing, Wail. Perkiraan ±15% beban satu kali YOLO (dihitung dari ukuran model, **belum diukur**). Perlu diubah ke
ONNX supaya memakai `onnxruntime` yang sudah ada.

**Hasil ukur teriakan di komputer** (sampel kecil: 4 teriakan, 1 tangisan, dan ±210 suara lain; bukan anak, bukan lewat mikrofon
vest):

| Keadaan | Teriakan terdeteksi | Tangisan | Salah deteksi |
|---|---|---|---|
| Ruang hening, Normal | 83–92% | 100% | 0–4,5% (terbanyak dari benturan keras) |
| Ruang hening, Ramai | 58–67% | 100% | 0% |
| Derau pesta | **0–25%** | 0–100% | 0% |

Jadi **di tempat ramai teriakan sering terlewat**. Yang membedakan adalah jarak mulut ke mikrofon, dan itu baru bisa diukur di vest.

**Model "tolong" (tahap terakhir):** cara merekam dan melatih ada di `model/suara/README.md`; model kecil pengenal kata, dilatih sendiri.
- ±30 orang termasuk anak-anak, masing-masing ±20 kali "tolong" (biasa, keras, panik), direkam **lewat mikrofon vest** di
  posisi pemakaian sebenarnya.
- Pembanding: kata mirip ("kolong", "bolong", "gotong", "tolak"), percakapan biasa, suara sekolah, jalan, dan pameran.
- Data latih dan uji dipisah **per orang**, supaya hasil ujinya jujur.
- Perlu izin orang tua untuk suara anak. **Repo ini publik, jadi rekaman tidak boleh masuk git.**
- Mengenali ucapan lewat internet tidak dipakai: suara anak keluar ke pihak lain, dan mati saat 4G putus.

### 4.5 Privasi
- Tanpa alarm dan tanpa pendengar, tidak ada suara yang disimpan atau dikirim keluar vest.
- Dashboard mencatat kapan dengar langsung dipakai. Mikrofon bisa dimatikan total (`mic.enabled`).
- Mikrofon menangkap orang lain juga. Beri tahu sekolah, dan pasang pemberitahuan saat pameran.

### 4.6 Casing
Lubang mikrofon menghadap depan, sejauh mungkin dari speaker, dengan busa tipis untuk angin dan gesekan kain.

## 5. Risiko yang harus dicek di perangkat

| Risiko | Cara cek | Bila gagal |
|---|---|---|
| Bluetooth Orange Pi memancar sambil tersambung ke band | Memancar 30 menit, lihat apakah data band putus | Band yang memancarkan kode |
| Alamat Bluetooth vest tidak berganti | Aplikasi pemindai BLE di HP | Atur privasi BlueZ, atau pancarkan dari band |
| HP merek tertentu menghentikan layanan latar belakang | HP anak dikunci 2 jam, lihat jeda laporan | Izin baterai dan Autostart; GPS vest tetap cadangan |
| Kabel USB tidak cukup untuk video + suara | `fps`, `dropped`, `mic_dropped` | Turunkan fps atau kualitas JPEG |
| Beban dan suhu CPU | Detail Perangkat, 20 menit di tempat ramai | Naikkan ambang saringan, perlebar jeda analisis |
| Alarm palsu | Hitung per jam di kelas, jalan, dan pameran | Atur ambang; `scream` tetap peringatan ringan |

Target awal untuk disepakati: teriakan dari pemakai terdeteksi ≥ 80%, alarm palsu tingkat 2 ≤ 1 per hari pemakaian.
Deteksi suara **tidak menggantikan tombol panic**.

## 6. Keputusan lanjutan (user, 01-01-2027)

| Hal | Keputusan |
|---|---|
| Data seluler HP anak | Selalu aktif |
| HP anak menjauh dari vest | Tampil di dashboard saja, tanpa notifikasi |
| Rekaman alarm | Dashboard **dan** Telegram. Salinan di Telegram tidak ikut terhapus setelah 7 hari |
| Bunyi vest saat `help_call` / `distress` | ~~Berbunyi seperti tombol panic~~ **Diganti 01-01-2027:** vest tidak berbunyi secara bawaan, diatur di Otomasi (TODO.md bagian G) |
| Layar HP anak | Ditambah **tombol darurat** (tahan 2 detik, memicu `panic` dengan sumber `phone`) |
| Urutan | Semua dikerjakan sekarang, diuji setelahnya |

## 7. Langkah kerja

✔ = kode jadi dan lulus uji di komputer. Kolom kanan untuk S2 dan S4 tetap harus dibuktikan di perangkat.

| Langkah | Isi | Selesai bila |
|---|---|---|
| S1 ✔ | Mikrofon: paket `05`, firmware, penyangga, dengar langsung, rekaman. `fake_vest.py` bisa memutar file WAV | Test lulus; suara WAV terdengar di dashboard dan di rekaman |
| S2 ✔ | Deteksi teriakan: proses suara, YAMNet, event, sensitivitas | Diuji dengan kumpulan rekaman teriakan dan suara ramai |
| S3 ✔ | HP anak: peran, token, pengiriman lokasi, pemilih lokasi, kode BLE | Test lulus; perpindahan sumber teruji di simulasi |
| S4 (alat jadi) | "Tolong": alat perekam, pengumpulan data, training, `help_call` | Target bagian 5 tercapai pada orang yang tidak ikut data latih |

Event baru (`scream`, `help_call`, `distress`) mengikuti daftar tempat di `CLAUDE.md` bagian Aturan.
