# Smart vest: rencana software dan kontrak data

Dibuat 01-01-2027, branch `smart-vest`. **Status: kontrak di bagian 3–6 menunggu persetujuan user.**
Bila bertentangan dengan `plan.md`, `WIRING.md`, atau `PROGRESS.md` bagian 2, dokumen ini yang berlaku untuk smart vest.
Desain fisik: artifact "Smart vest dan band", versi 2.

## 1. Keputusan user (01-01-2027)

| Topik | Keputusan |
|---|---|
| Bentuk | Vest versi 2: satu modul di punggung, kamera + speaker di dada. Kacamata diganti total (tersimpan di `final`) |
| Kamera | XIAO ESP32S3 Sense mengirim video ke Orange Pi lewat **USB**, bukan Wi-Fi |
| Suara | **MAX98357A di punggung**, dikendalikan langsung Orange Pi. Mengganti amplifier Bluetooth HW-BT |
| Detak jantung | Band terpisah (ESP32-C3 + MAX30102) lewat **BLE** |
| Jaringan lokal | **Tenda U11 menjadi AP** 5 GHz untuk SSH, web, dan perangkat lain, karena 2,4 GHz rawan gangguan saat pameran. Internet modem 4G diteruskan ke perangkat di AP |
| Tombol panic | Kodenya tetap disiapkan. **LED status dihapus** |
| Hardware | Ditata user. Belum bisa diakses saat dokumen ini ditulis, jadi semua yang menyentuh hardware **belum teruji** |

## 2. Gambaran

```
XIAO (dada) ──USB──┐
Modem 4G ────USB───┼─ hub ─ Orange Pi (punggung) ─I2S─ MAX98357A ─2 kabel─ speaker (dada)
Tenda U11 ───USB───┘            │ UART GPS · I2C INA219 · GPIO panic
   └─ AP 5 GHz ⇠ HP, laptop     └─ Bluetooth internal ⇠ BLE ⇠ band (pergelangan)
```

Kamera dan band tidak lagi memakai Wi-Fi atau MQTT. Mosquitto dilepas setelah keduanya berjalan, sehingga
broker tanpa password juga ikut hilang. Wi-Fi internal Orange Pi dimatikan supaya antenanya dipakai BLE saja.

## 3. Kontrak kamera: USB serial (CDC)

Dipilih protokol paket di atas USB serial, bukan webcam UVC: video, status, dan pengaturan sensor lewat satu kabel
yang sama, upload firmware tetap lewat port itu, dan build Arduino/PlatformIO sekarang tetap dipakai.
Konsekuensi: kamera tidak muncul sebagai webcam biasa. Kecepatan nyatanya **harus diukur**; kebutuhan QVGA 10 fps
sekitar 100–150 KB/s (perkiraan).

Port: `/dev/guardian-cam` (aturan udev, VID Espressif `303a`).

Satu paket, angka little-endian:

| Byte | Isi |
|---|---|
| 0–3 | penanda `47 44 56 31` (`GDV1`) |
| 4 | jenis |
| 5 | cadangan, 0 |
| 6–7 | nomor urut (u16), untuk menghitung paket hilang |
| 8–11 | panjang isi (u32), maks 262144 |
| 12–15 | CRC32 (zlib) byte 4–11 + isi |
| 16… | isi |

| Jenis | Arah | Isi |
|---|---|---|
| `01` frame | XIAO → Pi | satu JPEG |
| `02` status | XIAO → Pi, 2 s | `{"uptime","heap","cam_ok","fps","dropped","fw"}` |
| `03` camera state | XIAO → Pi | sama dengan `glasses/camera/state` lama, termasuk `errors` |
| `04` log | XIAO → Pi | teks |
| `10` camera set | Pi → XIAO | sama dengan `glasses/camera/set` lama |
| `11` cmd | Pi → XIAO | `{"hello":true}`, `{"stream":bool}`, `{"reboot":true}` |

Aturan:
- CRC salah atau panjang tidak masuk akal: buang, lalu cari penanda berikutnya.
- XIAO tidak mengantre frame. Bila USB penuh, frame dibuang (`dropped`), supaya gambar selalu terbaru.
- Pi mengirim `hello` saat tersambung. XIAO membalas `status` + `camera state`, lalu Pi mengirim ulang preset aktif.
- Kamera dianggap offline bila tidak ada frame selama `camera.offline_timeout_s`.

## 4. Kontrak band: BLE

Nama iklan `GUIDEO-Band`. Orange Pi sebagai central (`bleak` di atas BlueZ).

| Service / characteristic | Isi |
|---|---|
| Heart Rate `180D` / `2A37`, notify 1 s | format standar: bpm + bit "sensor menempel". Tidak menempel → bpm 0 |
| Battery `180F` / `2A19`, notify | persen. **Opsional**: daftar komponen band belum memuat pembagi tegangan baterai |
| Device Information `180A` / `2A26` | versi firmware |
| Diagnostik (UUID sendiri), notify 1 s | `ir` (u32) untuk kalibrasi |

- Alamat band disimpan di `band.address`. Hanya alamat itu yang disambung, supaya band lain di pameran tidak terbaca.
- Pairing dengan enkripsi, karena datanya detak jantung anak.
- Putus → sambung ulang otomatis. Data > `heart_rate.stale_s` tidak dipakai.
- Hitungan "harus bertahan N detik" (`hr_high`/`hr_low`) **direset** bila ada jeda data. Sekarang belum: satu sampel
  tinggi setelah band lama terputus bisa langsung memicu alarm.
- MAX30102 di pergelangan lebih lemah dan mudah terganggu gerakan dibanding ujung jari. Ambang IR dan arus LED
  perlu dikalibrasi ulang di hardware.

## 5. Suara dan pin

`speaker.device` diarahkan ke kartu ALSA MAX98357A (nama pasti setelah overlay aktif). Kode pemutar, prioritas, suara
kustom, dan bicara langsung tetap. Blok `speaker.bluetooth`, keepalive, dan jeda awal 1200 ms tidak dipakai lagi.

| MAX98357A | Pin header (rencana, **VERIFIKASI**) |
|---|---|
| VIN / GND | 5 V / GND |
| BCLK | 12 (PI1) |
| LRC | 35 (PI2), bekas LED hijau |
| DIN | 40 (PI3) |

**Risiko terbesar proyek ini:** beberapa pengguna melaporkan kartu suara I2S tidak muncul di Orange Pi Zero 2W,
termasuk dengan MAX98357A. Uji ini dulu sebelum mencetak casing. Overlay I2S juga bisa ikut mengambil PI0 (pin 29)
yang dipakai tombol panic; bila begitu, tombol pindah ke pin 32 (PI11, line 267).
Cadangan: sound card USB + PAM8403 (sudah ada di `WIRING.md`), cukup mengganti `speaker.device`.

## 6. Jaringan

- AP dibuat lewat NetworkManager (`ipv4.method shared`), yang sekaligus memberi IP dan meneruskan internet modem (NAT).
  Butuh paket `dnsmasq`.
- SSID `GUIDEO`, 5 GHz, WPA2. Password tidak disimpan di git. IP Orange Pi `192.168.60.1/24`, supaya tidak bentrok
  dengan modem `192.168.100.0/24`.
- Lokal: `ssh teen@192.168.60.1`, web `http://192.168.60.1:8000` atau `http://guardian.local:8000`. Tetap jalan walau 4G mati.
- **Bicara langsung, rekam suara, dan notifikasi HP butuh HTTPS**, jadi tetap lewat alamat Funnel
  (bisa dibuka dari AP selama internet modem hidup).
- Perangkat yang tersambung ikut memakai kuota 4G.
- **Belum pasti:** driver Linux komunitas untuk Tenda U11 (AIC8800D80) ada, tetapi mode AP-nya belum terbukti.
  Cadangan: AP dari Wi-Fi internal, dengan risiko mengganggu BLE karena antenanya sama.

## 7. Perubahan di aplikasi

- Status `glasses` dipecah menjadi `camera` dan `band`.
- Event baru `camera_offline` dan `band_offline`. Label `glasses_offline` tetap ada supaya riwayat lama terbaca,
  dan aturan otomasi lama yang memakainya diarahkan ke `camera_offline`.
- Sensor otomasi baterai/sinyal kacamata diganti baterai dan sinyal band. Blok LED dihapus.
- Teks "kacamata" di dashboard, Telegram, dan notifikasi diganti kamera, band, atau vest.

## 8. Urutan kerja

| # | Pekerjaan | Status |
|---|---|---|
| 1 | Rencana + kontrak (dokumen ini) | Menunggu persetujuan |
| 2 | Data detak dan deteksi basi tidak dipakai lagi | **Selesai** 01-01-2027, unit test |
| 3 | Penerima kamera USB di `sbc/` + simulator kamera | – |
| 4 | Penerima band BLE di `sbc/` + simulator band | – |
| 5 | Firmware kamera (USB, tanpa Wi-Fi/MQTT/MAX30102) | – |
| 6 | Firmware band ESP32-C3 (folder baru) | – |
| 7 | Event, otomasi, dashboard; hapus LED, HW-BT, MQTT | – |
| 8 | Skrip AP + penerusan internet, overlay I2S, udev | – |
| 9 | Uji hardware | Menunggu hardware |

Hal yang masih perlu diputuskan: foto pada event panic saat kamera offline masih memakai frame terakhir, yang bisa
sudah lama. Usulan: foto > 10 detik tidak dilampirkan.
