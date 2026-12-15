# Guardian: paket desain ulang dashboard

Guardian adalah perangkat keamanan anak: kacamata berkamera dan perangkat saku. Dashboard ini dipakai
**orang tua**, terutama di HP, untuk memantau anak dan bereaksi cepat saat ada alarm.

## Mencoba
Buka `guardian-demo.html` di Chrome, Edge, atau Firefox. Tidak perlu instalasi. Internet dibutuhkan untuk
peta dan editor blok (tab Otomasi). Semua data, lokasi, dan video adalah simulasi.

Tombol **DEMO** di kiri bawah memicu keadaan yang jarang muncul: alarm, kacamata terputus, baterai kritis,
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
2. Pertahankan kelas yang dipakai JavaScript: `hidden`, `active`, `on`/`off`, `ok`/`warn`/`bad`, `wait`/`live`,
   `full`, `bars`, `mid`/`low`, `sev1`–`sev3`, `acked`. Gayanya bebas.
3. Tetap HTML, CSS, dan JavaScript biasa, tanpa framework atau proses build: perangkatnya komputer kecil.
4. Ringan dan nyaman di HP (lebar 360 px ke atas). Bahasa antarmuka: Indonesia.

Kalau lebih suka membuat mockup (Figma dan sejenisnya), itu juga boleh.

## Halaman
1. **Live**: video, kondisi anak dan perangkat, tombol bicara langsung
2. **Peta**: posisi dan jejak 60 menit terakhir
3. **Zona**: mengatur zona rawan
4. **Riwayat**: daftar kejadian, menandai sudah ditangani
5. **Kamera**: pengaturan gambar, rekam dataset (teknis)
6. **Otomasi**: aturan kustom dengan blok, pustaka suara
7. **Pengaturan**: ambang alarm, uji perangkat, diagnostik (teknis)

## Mengirim hasil
Kirim kembali folder `sumber/`, atau file mockup-nya.
