# Aplikasi GUIDEO (Android)

Dashboard vest dalam satu aplikasi: jalur lokal dan internet, panggilan darurat dua arah, dan alarm walau aplikasi ditutup.
Webserver tetap di Orange Pi. Dashboard ikut di dalam APK (disalin dari `sbc/web` saat build), jadi semua halaman terbuka walau vest
mati; bila milik vest lebih baru (`guideo-web` di `index.html`), versi vest yang dipakai.
Android 8 ke atas.

## Memasang
1. Ambil `GUIDEO-1.0.x.apk` yang dikirim di obrolan. GitHub → tab **Actions** → **APK Android** → **Artifacts** baru bisa dipakai setelah
   tagihan akun GitHub beres.
2. Buka file `.apk` di HP, izinkan "instal aplikasi tidak dikenal".
3. Buka GUIDEO, pilih **HP orang tua** atau **HP anak**, izinkan notifikasi dan latar belakang (baterai). HP orang tua masuk dengan password
   dashboard (pengelola) atau kode undangan dari menu Perangkat (pemantau). Vest harus menjalankan versi `smart-vest` yang sama barunya.
4. Xiaomi/Oppo/Vivo/Realme: nyalakan juga **Autostart** dan baterai **Tanpa batasan** di info aplikasi.
5. Kalau dulu memakai GUIDEO di browser HP ini, matikan notifikasinya di sana supaya alarm tidak muncul dua kali.

## Kunci tanda tangan (sekali, sebelum dipakai rutin)
Tanpa kunci tetap, setiap build memakai kunci sementara, jadi versi lama harus dihapus dulu sebelum memasang yang baru.
Jalankan di laptop (butuh Java), lalu **simpan file dan password-nya; jangan di-commit**:
```bash
keytool -genkeypair -keystore guideo.jks -storetype PKCS12 -alias guideo -keyalg RSA -keysize 3072 -validity 10000 -dname CN=GUIDEO
base64 -w0 guideo.jks      # Windows: [Convert]::ToBase64String([IO.File]::ReadAllBytes("guideo.jks"))
```
GitHub → Settings → Secrets and variables → Actions → **New repository secret**:
`GUIDEO_KEYSTORE_B64` (hasil base64) dan `GUIDEO_KEYSTORE_PASSWORD`.

## Jalur
Titik di kanan atas: hijau = tersambung ke vest, merah = tidak. Ketuk titik itu, atau **Jaringan** di menu samping, untuk melihat sebabnya dan memilih:
| Pilihan | Perilaku |
|---|---|
| Otomatis | Hotspot bila vest ada di sana, selain itu internet |
| Lokal | Hanya Wi-Fi GUIDEO, tanpa DNS dan tanpa internet |
| Internet | Selalu lewat Tailscale. Di hotspot GUIDEO memakai data seluler HP |

- Vest dicari di gateway Wi-Fi, lalu dipastikan lewat sertifikat HTTPS-nya. Jadi jalur lokal butuh `deploy/setup_https.sh`.
- Perpindahan otomatis ditunda selama bicara langsung, asalkan jalur lamanya masih hidup.
- **Alarm latar belakang dan HP anak selalu otomatis**, tidak mengikuti pilihan ini.

## Darurat
- HP orang tua membunyikan sirene sampai dijawab, juga saat terkunci. Volume alarm dinaikkan ke minimal dua pertiga, lalu dikembalikan.
- **Jawab** = mendengar dan berbicara. **Diamkan** hanya menghentikan sirene di HP itu. **Tandai aman** menutup kejadian di semua HP.
- Menutup telepon atau terputus tanpa **Tandai aman** → semua HP orang tua berbunyi lagi setelah 10 detik. Yang terputus disambung sendiri.
- Tidak dijawab siapa pun → rekamannya disimpan di HP orang tua (paling banyak 100, dihapus saat keluar).

## YOLO di HP
Selama di hotspot, HP menjalankan deteksi untuk vest (SMART_VEST.md bagian 7.3): HP orang tua selama aplikasinya terbuka, HP anak juga saat
layar mati. Pengelola mengatur tiap HP di menu Perangkat → **Bantuan YOLO dari HP**: nyala/mati, kinerja, kapan, batas baterai, batas suhu, dan HP
mana yang dipakai. Kartu Kamera menampilkan siapa yang mendeteksi. Dimatikan seluruhnya lewat `vision.assist.enabled` di `config.yaml` vest.

Membantu saat layar mati butuh **Alarm latar belakang** (HP orang tua) atau HP anak yang sudah dipasangkan, karena jalurnya dipegang layanan itu.

## HP anak
Pilih **HP anak** saat pertama dibuka, lalu menu ☰ → **Pairing ke vest** → password dashboard dan nomor orang tua. Yang ada hanya status dan
**tombol darurat**: tahan 2 detik menyalakan (mikrofon HP ikut menyala), tahan 2 detik lagi mematikan. Kembali menjadi HP orang tua juga
butuh password. Vest tidak terjangkau atau tidak ada yang menjawab → muncul tombol **Telepon orang tua** (pulsa biasa).

- Lokasi dikirim hanya selama HP dekat vest: kode BLE vest terdengar, atau HP di hotspot GUIDEO. Selain itu dipakai GPS vest.
- Izin yang diminta: lokasi tepat, **lokasi sepanjang waktu**, perangkat di sekitar (Bluetooth), notifikasi, dan baterai. Layar HP anak
  menampilkan satu per satu yang masih kurang. Xiaomi/Oppo/Vivo/Realme: nyalakan juga Autostart.
- Tombol darurat butuh sambungan ke vest (hotspot, atau internet di kedua sisi). Bila gagal, layar mengatakannya dan terus mencoba 10 menit.
- Aplikasi yang mati di tengah panggilan melanjutkannya sendiri. Bila Android membisukan mikrofonnya, muncul notifikasi **Ketuk supaya
  suaramu terdengar**; selama itu vest memakai mikrofonnya sendiri bila HP di dekatnya.
- Hanya satu HP anak aktif. Memasangkan HP baru melepas yang lama; orang tua juga bisa melepasnya dari dashboard.

## Mencoba dengan vest simulasi
Jalankan `tools/fake_vest.py` dan `python -m guardian` di laptop (`sbc/README.md`), HP di Wi-Fi yang sama. Di aplikasi:
ketuk titik status → Pengaturan aplikasi → isi **IP vest** dengan IP laptop dan nyalakan **Izinkan HTTP**. Bicara langsung tidak jalan
lewat HTTP. Matikan lagi pilihan itu sesudahnya.

## Isi
- `core/` Kotlin tanpa Android: `RouteKeeper` (pemilih jalur), `TunnelProxy` (proxy 127.0.0.1 untuk WebView, hanya ke vest,
  HTTPS tidak dibuka), `AlarmClient` (`/ws/alarm`, minta ulang yang terlewat),
  `ChildClient` (kapan lokasi dikirim), `PanicLine` (panggilan darurat yang diulang sampai diterima, suara), `Yolo` (langkahnya sama dengan
  `vision/detector.py`) + `AssistClient` (`/ws/assist`).
- `app/` `MainActivity` (WebView, jembatan `guideoApp` ↔ `App.send` di `app.js`), `WebFiles` (dashboard di dalam APK), `AlarmService` + `Siren` +
  `Recordings` (layanan latar belakang), `PhoneNetworks` (Wi-Fi/seluler), `PhoneYolo`, `PhoneAudio`,
  `ChildActivity` + `ChildService` (HP anak: layar, pemindaian BLE, lokasi, mikrofon).

```bash
./gradlew -PtanpaAndroid :core:test                       # tanpa Android SDK
GUARDIAN_PY=../sbc/.venv/bin/python ./gradlew :core:test  # ditambah uji terhadap API vest asli
./gradlew :app:assembleRelease                            # butuh Android SDK; emulator x86_64: tambah -Pemulator
```
