# Data publik untuk latihan awal

Dicari 02-01-2027 sebagai pengganti RWF-2000. Tidak ada video yang diunduh.

**Belum ada satu pun yang boleh dipakai berdasarkan catatan ini.** Dari tempat pencarian dilakukan, halaman resmi selain GitHub tidak bisa dibuka.
Baris "belum" hanya dibaca dari ringkasan hasil pencarian. Sebelum mengunduh, buka halaman resminya, baca lisensinya, lalu ubah statusnya di sini
beserta tanggalnya.

| Nama | Sumber resmi | Lisensi | Ukuran | Kecocokan untuk kamera dada | Status |
|---|---|---|---|---|---|
| **Bus Violence** | [Zenodo 7044203](https://zenodo.org/records/7044203) | Menurut ringkasan: Creative Commons Attribution, **untuk pemakaian non-komersial**. Versi lisensinya belum terbaca | 1.400 klip: 700 kekerasan (diperankan), 700 bukan. ±449 MB | Sedang: dekat, ruang sempit, bus bergerak. Kameranya tetap terpasang di bus | belum |
| **AIRTLab** | [GitHub airtlab](https://github.com/airtlab/A-Dataset-for-Automatic-Violence-Detection-in-Videos), [artikel](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7725718/) | Tidak ditemukan. Label "MIT" ada pada salinan orang lain, bukan dari pembuatnya | 350 klip 1920×1080 | Sedang: pembandingnya berpelukan, tepuk tangan, dan tos. Dua kamera tetap | belum |
| **NTU RGB+D / 120** | [ROSE Lab NTU](https://rose1.ntu.edu.sg/dataset/actionRecognition/) | Menurut ringkasan: hanya riset akademik non-komersial, lewat permohonan. Dilarang menyebar ulang atau membuat data turunan tanpa izin | Belum dicatat | Belum dinilai. Periksa dulu jenis aksi dua orangnya | belum |
| **NTU CCTV-Fights** | [ROSE Lab NTU](https://rose1.ntu.edu.sg/dataset/cctvFights/) | Tidak ditemukan | 1.000 video perkelahian nyata dari CCTV dan kamera genggam | Sedang: bagian kamera genggam ikut bergoyang | belum |
| **UBI-Fights** | [SOCIA Lab UBI](https://socia-lab.di.ubi.pt/EventDetection) | Tidak ditemukan | 1.000 video, 216 berisi perkelahian, ±80 jam, label per gambar | Belum dinilai | belum |
| **DVD** | [arXiv 2506.05372](https://arxiv.org/abs/2506.05372) | Tidak ditemukan. Penulisnya menyatakan akan dibagikan setelah makalah diterima | 500 video, 2,7 juta gambar, label per gambar | Belum dinilai | belum |
| **EgoPolice** | [arXiv 2607.06468](https://arxiv.org/abs/2607.06468) | Tidak ditemukan | 2.684 video, ±185 jam | Sudut kameranya paling mirip (kamera badan). Isinya kejadian nyata dengan orang terluka | belum |
| **RWF-2000** | [GitHub mchengny](https://github.com/mchengny/RWF2000-Video-Database-for-Violence-Detection) | "Without the approval of the SMIIP Lab, the RWF-2000 database is not allowed to be modified and redistributed"; pemakaian komersial juga perlu izin. **Videonya tidak lagi dibagikan** | 2.000 klip 5 detik | Rendah: kamera pengawas | **terverifikasi dari halaman resmi** (README, 02-01-2027) |

Kolom kecocokan adalah penilaian dari keterangan di atas, bukan hasil uji.

## Anjuran
1. Periksa **Bus Violence** lebih dulu: lisensinya paling jelas menurut ringkasan, adegannya diperankan, dan ukurannya kecil.
2. Lalu **AIRTLab**, karena pembandingnya sama dengan yang kita butuhkan. Bila lisensinya tetap tidak ada, minta izin tertulis ke pembuatnya.
3. Jangan memakai salinan di Kaggle, Roboflow, atau akun Hugging Face orang lain. Salinan bukan izin.
4. "Non-komersial" berarti model yang dilatih dengan data itu jangan dipakai untuk produk yang dijual sebelum pembuat datanya ditanya.
5. Tidak ditemukan data perkelahian dari kamera dada yang lisensinya jelas. Adegan peran sendiri tetap wajib, dan data uji hanya dari sana.

Video publik disimpan di `model/perkelahian/work/` (sudah di-ignore), tidak di git.
