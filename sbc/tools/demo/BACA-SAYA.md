# GUIDEO: paket desain dashboard

GUIDEO adalah perangkat keamanan anak: vest berkamera dan band detak jantung. Dashboard ini dipakai
**orang tua**, terutama di HP, untuk memantau anak dan bereaksi cepat saat ada alarm.

## Mencoba
Buka `guardian-demo.html` di Chrome, Edge, atau Firefox. Tidak perlu instalasi. Internet dibutuhkan untuk
peta dan editor blok (tab Otomasi). Semua data, lokasi, dan video adalah simulasi.

Tombol **DEMO** di kiri bawah memicu keadaan yang jarang muncul: alarm, kamera dan band terputus, baterai kritis,
daftar kosong, layar login. Desain baru perlu mencakup semua keadaan itu.

## Mendesain ulang
Bekerja di folder `sumber/`, lalu buka `sumber/index.html` untuk melihat hasilnya.

| File | Isi | Boleh diubah |
|---|---|---|
| `style.css` | semua tampilan | bebas |
| `index.html` | susunan halaman | bebas, dengan syarat di bawah |
| `app.js`, `automation.js` | logika; sebagian HTML (kartu riwayat, zona, chip, suara) dibuat di sini | hanya bagian template HTML |
| `demo-data.js`, `demo-mock.js`, `talk-demo.js` | data dan server tiruan | jangan |

Syarat agar desain bisa dipasang kembali ke perangkat:
1. Pertahankan semua `id`, `name`, dan atribut `data-*`. Elemennya boleh dipindah, dibungkus, atau diberi kelas baru.
2. Pertahankan kelas yang dipakai JavaScript: `hidden`, `active`, `is-active`, `is-open`, `is-on`, `is-sub`, `is-hidden`,
   `on`/`off`, `ok`/`warn`/`bad`, `wait`/`live`, `full`, `bars`, `mid`/`low`, `pulse`, `sev1`–`sev3`. Gayanya bebas.
3. Tetap HTML, CSS, dan JavaScript biasa, tanpa framework atau proses build: perangkatnya komputer kecil.
4. Ringan dan nyaman di HP (lebar 360 px ke atas). Bahasa antarmuka: Indonesia.

Kalau lebih suka membuat mockup (Figma dan sejenisnya), itu juga boleh.

## Halaman
Bar bawah: **Live**, **Peta**, **Zona**. Sidebar: **Pengaturan**, **Riwayat**, **Kamera**, **Detail**, **Otomasi**.

Bagian ini belum ada di GSM dan dibuat sementara, jadi paling membutuhkan revisi. Cari `DESAIN SEMENTARA` di `index.html`
dan `style.css`:
1. **Pop-up alarm** dan pengingat alarm di Live
2. **Tuning Kamera**: pratinjau, preset, pengaturan gambar, rekam dataset (teknis)
3. **Detail**: status kamera, band, dan vest
4. **Otomasi**: bingkai editor blok dan log aturan

## Mengirim hasil
Kirim kembali folder `sumber/`, atau file mockup-nya.
