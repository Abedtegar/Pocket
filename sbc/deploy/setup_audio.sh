#!/usr/bin/env bash
# Device ALSA "guardian": dmix (alarm dan bicara langsung terdengar bersamaan) + volume perangkat lunak,
# karena MAX98357A tidak punya kontrol volume. Jalankan setelah kartunya muncul di `aplay -l`:
#   bash deploy/setup_audio.sh NAMA_KARTU      # mis. nama di dalam [ ] pada /proc/asound/cards
set -euo pipefail
CARD="${1:-}"
if [ -z "$CARD" ]; then
  echo "Kartu yang ada:"; cat /proc/asound/cards 2>/dev/null || echo "  (tidak ada)"
  echo "Jalankan lagi: bash deploy/setup_audio.sh NAMA_KARTU"; exit 2
fi
[ -e "/proc/asound/$CARD" ] || { echo "kartu '$CARD' tidak ada di /proc/asound" >&2; exit 1; }
sudo install -d /etc/alsa/conf.d
sudo tee /etc/alsa/conf.d/60-guardian.conf >/dev/null <<EOF
pcm.guardian_mix {
  type dmix
  ipc_key 47445631
  ipc_perm 0660
  ipc_gid audio
  slave { pcm "hw:CARD=$CARD,DEV=0" format S16_LE rate 48000 channels 2 period_size 1024 buffer_size 8192 }
}
pcm.guardian_vol {
  type softvol
  slave.pcm guardian_mix
  control { name "Guardian" card "$CARD" }
  min_dB -40.0
  max_dB 0.0
}
pcm.guardian {
  type plug
  slave.pcm guardian_vol
  hint { show on description "Speaker vest" }
}
EOF
# kontrol volume baru dibuat saat device pertama kali dibuka
head -c 19200 /dev/zero | aplay -q -t raw -f S16_LE -r 48000 -c 2 -D guardian
amixer -c "$CARD" sget Guardian
echo
echo "Isi di config.yaml -> speaker: { device: guardian, card: $CARD, mixer_control: Guardian }"
echo "Uji: .venv/bin/python tools/check_speaker.py"
