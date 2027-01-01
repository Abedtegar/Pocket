#!/usr/bin/env bash
# Setup pocket device di Orange Pi Zero 2W (jalankan dari folder sbc/):
#   bash deploy/setup_pi.sh
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "GAGAL: jalankan tanpa sudo; skrip ini meminta sudo sendiri bila perlu" >&2; exit 1; }
cd "$(dirname "$0")/.."

echo "== paket sistem =="
sudo apt-get update
sudo apt-get install -y python3-venv python3-dev bluez dnsmasq-base iw wireless-regdb ffmpeg alsa-utils i2c-tools \
  libgpiod-dev gpiod avahi-daemon libnss-mdns

echo "== grup akses hardware =="
for g in gpio i2c dialout audio; do
  getent group "$g" >/dev/null || sudo groupadd "$g"
  sudo usermod -aG "$g" "$USER"
done

echo "== hostname + mDNS (guardian.local) =="
sudo hostnamectl set-hostname guardian
sudo systemctl enable --now avahi-daemon

echo "== bluetooth (band detak jantung) =="
sudo systemctl enable --now bluetooth.service

# Sisa versi kacamata: broker MQTT tanpa password tidak dipakai lagi.
if [ -f /etc/mosquitto/conf.d/guardian.conf ]; then
  sudo systemctl disable --now mosquitto || true
  sudo rm /etc/mosquitto/conf.d/guardian.conf
fi

echo "== venv + dependensi =="
python3 -m venv .venv
.venv/bin/pip install --upgrade pip wheel
.venv/bin/pip install -r requirements.txt

echo "== aset =="
.venv/bin/python tools/make_sounds.py
.venv/bin/python tools/make_icons.py
mkdir -p data models
sudo chown -R "$USER:" data                # sisa pemasangan lama lewat sudo: guardian tidak bisa menulis ke sana
[ ! -f .env ] || sudo chown "$USER:" .env
[ -f .env ] || { cp .env.example .env; echo "!! isi .env (python tools/hash_password.py)"; }

echo "== izin shutdown =="
sudo visudo -cf deploy/guardian-shutdown.sudoers && \
  sudo install -m 440 deploy/guardian-shutdown.sudoers /etc/sudoers.d/guardian-shutdown

echo "== aturan udev agar grup gpio/i2c bisa akses perangkat =="
sudo install -m 644 deploy/60-guardian.rules /etc/udev/rules.d/60-guardian.rules
sudo udevadm control --reload-rules && sudo udevadm trigger

echo "== service =="
sudo install -m 644 systemd/guardian.service /etc/systemd/system/guardian.service
sudo systemctl daemon-reload
echo "Selesai. Verifikasi pin di config.yaml, lalu: sudo systemctl enable --now guardian"
echo "Logout/login ulang agar keanggotaan grup berlaku."
