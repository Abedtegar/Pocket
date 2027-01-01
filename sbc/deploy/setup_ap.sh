#!/usr/bin/env bash
# Hotspot lokal 5 GHz dari Tenda U11 + penerusan internet modem 4G (docs/SMART_VEST.md bagian 6).
#   bash deploy/setup_ap.sh                          # buat/perbarui hotspot, password ditanya
#   bash deploy/setup_ap.sh --matikan-wifi-internal  # setelah hotspot terbukti jalan
#   bash deploy/setup_ap.sh --hapus                  # kembalikan semua
# Opsi: --iface wlanX  --ssid GUIDEO  --channel 149
set -euo pipefail
SSID=GUIDEO CHANNEL=149 IFACE="" AKSI=pasang CON=guardian-ap ADDR=192.168.60.1/24
CONF=/etc/NetworkManager/conf.d/guardian-wifi-internal.conf
while [ $# -gt 0 ]; do
  case "$1" in
    --iface) IFACE="$2"; shift 2 ;;
    --ssid) SSID="$2"; shift 2 ;;
    --channel) CHANNEL="$2"; shift 2 ;;
    --matikan-wifi-internal) AKSI=internal; shift ;;
    --hapus) AKSI=hapus; shift ;;
    *) echo "opsi tidak dikenal: $1" >&2; exit 2 ;;
  esac
done
die() { echo "GAGAL: $*" >&2; exit 1; }
command -v nmcli >/dev/null || die "NetworkManager (nmcli) tidak ada"

wifi_list() {  # wifi_list usb | internal
  local p bus
  for p in /sys/class/net/*/wireless; do
    [ -e "$p" ] || continue
    p="${p%/wireless}"
    case "$(readlink -f "$p/device")" in */usb*) bus=usb ;; *) bus=internal ;; esac
    if [ "$bus" = "$1" ]; then basename "$p"; fi
  done
}

if [ "$AKSI" = hapus ]; then
  sudo nmcli connection delete "$CON" 2>/dev/null || echo "hotspot $CON memang belum ada"
  sudo rm -f "$CONF"
  sudo nmcli general reload
  echo "Hotspot dihapus dan Wi-Fi internal dikelola NetworkManager lagi."
  exit 0
fi

if [ "$AKSI" = internal ]; then
  [ "$(nmcli -g GENERAL.STATE connection show "$CON" 2>/dev/null)" = activated ] || die "hotspot $CON belum aktif; pasang dulu"
  INTERNAL="$(wifi_list internal | head -n1)"
  [ -n "$INTERNAL" ] || die "Wi-Fi internal tidak ditemukan"
  RUTE="$(ip -o route get 1.1.1.1 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p')"
  [ "$RUTE" != "$INTERNAL" ] || die "internet masih lewat Wi-Fi internal ($INTERNAL). Modem harus muncul sebagai jaringan USB dulu (ip -br addr)"
  [ -n "$RUTE" ] || die "belum ada jalur internet; periksa modem USB"
  MAC="$(cat "/sys/class/net/$INTERNAL/address")"
  echo "Wi-Fi internal $INTERNAL ($MAC) dimatikan. SSH lewat Wi-Fi itu akan putus; pakai hotspot $SSID."
  printf '[keyfile]\nunmanaged-devices=mac:%s\n' "$MAC" | sudo tee "$CONF" >/dev/null
  sudo nmcli device disconnect "$INTERNAL" 2>/dev/null || true
  sudo nmcli general reload
  sudo ip link set "$INTERNAL" down
  exit 0
fi

command -v dnsmasq >/dev/null || die "pasang dulu dnsmasq (pacman -S dnsmasq / apt install dnsmasq-base)"
if [ -z "$IFACE" ]; then
  mapfile -t USB < <(wifi_list usb)
  [ "${#USB[@]}" -gt 0 ] || die "Wi-Fi USB tidak ditemukan. Cek lsusb dan driver Tenda U11 (AIC8800D80)"
  [ "${#USB[@]}" -eq 1 ] || die "ada beberapa Wi-Fi USB (${USB[*]}); pilih dengan --iface"
  IFACE="${USB[0]}"
fi
[ -e "/sys/class/net/$IFACE/wireless" ] || die "$IFACE bukan antarmuka Wi-Fi"
if command -v iw >/dev/null; then
  PHY="phy$(iw dev "$IFACE" info | sed -n 's/.*wiphy \([0-9]*\).*/\1/p')"
  grep -qE '^[[:space:]]+\* AP$' <<<"$(iw phy "$PHY" info)" || die "driver $IFACE tidak mendukung mode AP (iw phy $PHY info)"
  sudo iw reg set ID || true
fi
PSK=""
while [ "${#PSK}" -lt 8 ] || [ "${#PSK}" -gt 63 ]; do
  read -rsp "Password hotspot $SSID (8-63 karakter): " PSK || die "password tidak diisi"
  echo
done

echo "== hotspot $SSID di $IFACE, kanal $CHANNEL =="
sudo nmcli connection delete "$CON" >/dev/null 2>&1 || true
sudo nmcli connection add type wifi con-name "$CON" ifname "$IFACE" ssid "$SSID" autoconnect yes \
  802-11-wireless.mode ap 802-11-wireless.band a 802-11-wireless.channel "$CHANNEL" \
  ipv4.method shared ipv4.addresses "$ADDR" ipv6.method disabled connection.mdns yes >/dev/null
# password lewat stdin, bukan argumen, supaya tidak terlihat di daftar proses
printf 'set 802-11-wireless-security.key-mgmt wpa-psk\nset 802-11-wireless-security.proto rsn\nset 802-11-wireless-security.pairwise ccmp\nset 802-11-wireless-security.psk %s\nsave persistent\nquit\n' "$PSK" \
  | sudo nmcli connection edit "$CON" >/dev/null
sudo nmcli connection up "$CON"
echo
echo "Sambungkan HP/laptop ke '$SSID', lalu:"
echo "  web : http://${ADDR%/*}:8000      ssh : ssh ${USER}@${ADDR%/*}"
echo "  satu alamat https untuk hotspot dan internet: bash deploy/setup_https.sh"
echo "Internet perangkat mengikuti modem 4G (memakai kuotanya)."
