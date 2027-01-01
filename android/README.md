# Aplikasi GUIDEO (Android)

Dashboard vest dalam satu aplikasi: jalur lokal dan internet, bicara langsung, dan alarm walau aplikasi ditutup.
Webserver tetap di Orange Pi; aplikasi memuat dashboard dari sana, jadi perubahan tampilan tidak perlu APK baru.
Android 8 ke atas.

## Memasang
1. GitHub → tab **Actions** → **APK Android** → run teratas → **Artifacts** → `GUIDEO-apk` (harus login GitHub).
2. Ekstrak zip-nya, buka file `.apk` di HP, izinkan "instal aplikasi tidak dikenal".
3. Buka GUIDEO, izinkan notifikasi dan latar belakang (baterai), lalu masukkan password dashboard.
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

## Tombol jalur
| Pilihan | Perilaku |
|---|---|
| Otomatis | Hotspot bila vest ada di sana, selain itu internet |
| Lokal | Hanya Wi-Fi GUIDEO, tanpa DNS dan tanpa internet |
| Internet | Selalu lewat Tailscale. Di hotspot GUIDEO memakai data seluler HP |

- Vest dicari di gateway Wi-Fi, lalu dipastikan lewat sertifikat HTTPS-nya. Jadi jalur lokal butuh `deploy/setup_https.sh`.
- Perpindahan otomatis ditunda selama bicara langsung, asalkan jalur lamanya masih hidup.
- **Alarm latar belakang selalu otomatis**, tidak mengikuti tombol ini.

## HP anak
Pengaturan → **Peran HP ini** → HP anak → password dashboard. Sesudahnya dashboard tidak bisa dibuka di HP itu; yang ada hanya
status dan **tombol darurat** (tahan 2 detik). Kembali menjadi HP orang tua juga butuh password.

- Lokasi dikirim hanya selama HP dekat vest: kode BLE vest terdengar, atau HP di hotspot GUIDEO. Selain itu dipakai GPS vest.
- Izin yang diminta: lokasi tepat, **lokasi sepanjang waktu**, perangkat di sekitar (Bluetooth), notifikasi, dan baterai. Layar HP anak
  menampilkan satu per satu yang masih kurang. Xiaomi/Oppo/Vivo/Realme: nyalakan juga Autostart.
- Tombol darurat butuh sambungan ke vest (hotspot, atau internet di kedua sisi). Bila gagal, layar mengatakannya dan terus mencoba 10 menit.
- Hanya satu HP anak aktif. Memasangkan HP baru melepas yang lama; orang tua juga bisa melepasnya dari dashboard.

## Mencoba dengan vest simulasi
Jalankan `tools/fake_vest.py` dan `python -m guardian` di laptop (`sbc/README.md`), HP di Wi-Fi yang sama. Di aplikasi:
tombol jalur → Pengaturan → isi **IP vest** dengan IP laptop dan nyalakan **Izinkan HTTP**. Bicara langsung tidak jalan
lewat HTTP. Matikan lagi pilihan itu sesudahnya.

## Isi
- `core/` Kotlin tanpa Android: `RouteKeeper` (pemilih jalur), `TunnelProxy` (proxy 127.0.0.1 untuk WebView, hanya ke vest,
  HTTPS tidak dibuka), `AlarmClient` (`/ws/alarm`, minta ulang yang terlewat),
  `ChildClient` (kapan lokasi dikirim, panggilan darurat yang diulang sampai diterima).
- `app/` `MainActivity` (WebView + tombol), `AlarmService` (layanan latar belakang), `PhoneNetworks` (Wi-Fi/seluler),
  `ChildActivity` + `ChildService` (HP anak: layar, pemindaian BLE, lokasi).

```bash
./gradlew -PtanpaAndroid :core:test                       # tanpa Android SDK
GUARDIAN_PY=../sbc/.venv/bin/python ./gradlew :core:test  # ditambah uji terhadap API vest asli
./gradlew :app:assembleRelease                            # butuh Android SDK
```
