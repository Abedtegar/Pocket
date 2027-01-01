#!/usr/bin/env bash
# Kumpulkan keterangan untuk mengaktifkan suara I2S (MAX98357A). Hanya membaca, tidak mengubah apa pun.
bagian() { printf '\n== %s ==\n' "$1"; }
bagian "kernel"; uname -a; tr -d '\0' < /proc/device-tree/model 2>/dev/null; echo
bagian "kartu suara"; cat /proc/asound/cards 2>/dev/null || echo "ALSA tidak aktif"
bagian "node audio di device tree"
find /proc/device-tree/ -maxdepth 3 \( -iname '*i2s*' -o -iname '*ahub*' -o -iname '*codec*' -o -iname '*sound*' \) 2>/dev/null |
  while read -r n; do printf '%s  status=%s  %s\n' "$n" "$(tr -d '\0' < "$n/status" 2>/dev/null || echo okay)" \
    "$(tr '\0' ' ' < "$n/compatible" 2>/dev/null)"; done
bagian "overlay yang tersedia"
ls /dtbs/allwinner/overlay /boot/dtb/allwinner/overlay /boot/dtbs/allwinner/overlay 2>/dev/null | grep -iE 'i2s|ahub|audio|sound' || echo "tidak ada overlay I2S"
grep -H FDTOVERLAYS /boot/extlinux/extlinux.conf 2>/dev/null
bagian "driver di kernel"
if [ -r /proc/config.gz ]; then zcat /proc/config.gz; else cat "/boot/config-$(uname -r)" 2>/dev/null; fi |
  grep -iE 'MAX98357A|SND_SUN|AHUB|SIMPLE_CARD' || echo "konfigurasi kernel tidak terbaca"
bagian "pesan kernel"; (dmesg 2>/dev/null || sudo -n dmesg 2>/dev/null) | grep -iE 'i2s|ahub|asoc|max98357' | tail -20
exit 0
