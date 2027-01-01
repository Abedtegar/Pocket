#!/usr/bin/env bash
# Satu alamat untuk hotspot dan internet (docs/SMART_VEST.md bagian 6).
#   bash deploy/setup_https.sh          # pasang / perbarui (jalankan setelah setup_ap.sh)
#   bash deploy/setup_https.sh --hapus
# Opsi: --nama guardian.tailXXXX.ts.net (bawaan: nama Orange Pi ini di Tailscale)
#
# 1. DNS hotspot menjawab nama Tailscale dengan IP Orange Pi, jadi data tidak keluar ke internet.
# 2. Sertifikat resmi dari `tailscale cert`, diperiksa tiap hari oleh timer; guardian memuat ulang sendiri.
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "GAGAL: jalankan tanpa sudo; skrip ini meminta sudo sendiri bila perlu" >&2; exit 1; }
cd "$(dirname "$0")/.."
SBC_DIR="$(pwd)"
RUN_USER="$USER"
NAMA="" HAPUS=0 IP=192.168.60.1 CON=guardian-ap
DNS_CONF=/etc/NetworkManager/dnsmasq-shared.d/guardian.conf
UNIT=/etc/systemd/system/guardian-cert
while [ $# -gt 0 ]; do
  case "$1" in
    --nama) NAMA="$2"; shift 2 ;;
    --hapus) HAPUS=1; shift ;;
    *) echo "opsi tidak dikenal: $1" >&2; exit 2 ;;
  esac
done
die() { echo "GAGAL: $*" >&2; exit 1; }

muat_ulang_hotspot() {  # dnsmasq hanya membaca konfigurasinya saat hotspot dinyalakan
  if [ "$(nmcli -g GENERAL.STATE connection show "$CON" 2>/dev/null)" = activated ]; then
    echo "Hotspot dinyalakan ulang; perangkat yang tersambung putus beberapa detik."
    sudo nmcli connection up "$CON" >/dev/null
  else
    echo "Hotspot $CON belum aktif; pengaturan berlaku saat hotspot menyala."
  fi
}

if [ "$HAPUS" = 1 ]; then
  sudo systemctl disable --now guardian-cert.timer 2>/dev/null || true
  sudo rm -f "$DNS_CONF" "$UNIT.service" "$UNIT.timer"
  sudo systemctl daemon-reload
  muat_ulang_hotspot
  echo "Dihapus. Sertifikat di data/tls/ dibiarkan; HTTPS lokal mati setelah folder itu dihapus dan guardian di-restart."
  exit 0
fi

command -v tailscale >/dev/null || die "tailscale tidak ada"
if [ -z "$NAMA" ]; then
  NAMA="$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')" \
    || die "tidak bisa membaca nama Tailscale; isi --nama"
fi
[[ "$NAMA" =~ ^[a-z0-9-]+(\.[a-z0-9-]+)+\.ts\.net$ ]] || die "nama tidak dikenal: '$NAMA'"
TS="$(command -v tailscale)"

echo "== sertifikat $NAMA (perlu internet) =="
sudo install -d -o "$RUN_USER" -m 700 "$SBC_DIR/data/tls"
# nama dan path ditulis tetap di unit milik root, supaya timer tidak menjalankan file yang bisa diubah user biasa
sudo tee "$UNIT.service" >/dev/null <<EOF
[Unit]
Description=Perpanjang sertifikat HTTPS Guardian
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
Type=oneshot
StateDirectory=guardian-cert
StateDirectoryMode=0700
ExecStart=$TS cert --min-validity 720h --cert-file /var/lib/guardian-cert/cert.pem --key-file /var/lib/guardian-cert/key.pem $NAMA
ExecStart=/usr/bin/install -o $RUN_USER -m 600 /var/lib/guardian-cert/key.pem "$SBC_DIR/data/tls/key.pem"
ExecStart=/usr/bin/install -o $RUN_USER -m 644 /var/lib/guardian-cert/cert.pem "$SBC_DIR/data/tls/cert.pem"
EOF
sudo tee "$UNIT.timer" >/dev/null <<EOF
[Unit]
Description=Periksa sertifikat HTTPS Guardian tiap hari

[Timer]
OnBootSec=5min
OnUnitActiveSec=1d
OnUnitInactiveSec=1d

[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
sudo systemctl start guardian-cert.service || die "sertifikat gagal dibuat; lihat: journalctl -u guardian-cert -n 20 (HTTPS Certificates harus aktif di admin Tailscale)"
sudo systemctl enable --now guardian-cert.timer

echo "== DNS hotspot: $NAMA -> $IP =="
sudo install -d -m 755 "$(dirname "$DNS_CONF")"
printf '# dibuat deploy/setup_https.sh\naddress=/%s/%s\nlocal=/%s/\n' "$NAMA" "$IP" "$NAMA" | sudo tee "$DNS_CONF" >/dev/null
muat_ulang_hotspot

echo
echo "Selesai. Guardian memuat sertifikat dalam 30 detik. Uji dari Orange Pi:"
echo "  curl -sI --resolve $NAMA:443:$IP https://$NAMA/ | head -1     # harus 200"
echo "Dari HP di hotspot GUIDEO: buka https://$NAMA ('DNS pribadi' Android harus Otomatis atau Nonaktif)."
