# sounds/

`python tools/make_sounds.py` membuat WAV placeholder (beep) yang belum ada; rekaman Anda tidak ditimpa:
`panic.wav`, `weapon.wav`, `hr.wav`, `zone.wav`, `offline.wav`, `battery.wav`, `test.wav`, `ready.wav` (nada "sistem siap").
Mengembalikan satu file ke beep bawaan: `python tools/make_sounds.py ready.wav`.

Ganti dengan rekaman suara arahan dengan nama file yang sama (isi suara masih keputusan terbuka K7).
Format yang aman untuk `aplay`: WAV PCM 16-bit, mono, 22050/44100 Hz.

Suara kustom (tab **Otomasi → Pustaka suara** di web: upload file atau rekam dari mikrofon HP) disimpan di
`data/sounds/<nama>.wav` dengan ID `custom:<nama>`; semua format dikonversi ffmpeg ke WAV mono 44.1 kHz (maks 60 s).
