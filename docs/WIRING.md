# Wiring vest — Orange Pi Zero 2W

> Smart vest (01-01-2027): LED dilepas, MAX98357A ditambah. Baris bertanda **VERIFIKASI** belum diuji di hardware.

Nomor pin = nomor fisik header 40-pin (pin 1 = kotak, dekat slot microSD; ganjil baris kiri, genap baris kanan).
Nomor line GPIO libgpiod (`gpiochip0`) = `bank × 32 + nomor` (PA=0 … PH=7, PI=8).

## Peta pin

| Komponen | Pin modul | → Pin header | Sinyal Orange Pi | Catatan |
|---|---|---|---|---|
| **INA219** | VCC | 1 | 3.3V | |
| | GND | 6 | GND | ground bersama baterai & Orange Pi |
| | SDA | 3 | PI8 TWI1_SDA | overlay `pi-i2c1` |
| | SCL | 5 | PI7 TWI1_SCL | alamat 0x40 |
| | VIN+ / VIN− | — | — | seri di sisi baterai: VIN+ ← baterai +, VIN− → input regulator 5V |
| **GPS VK2828U7G5LF** | VCC | 17 | 3.3V | 3.3V agar level TX GPS aman untuk pin 3.3V |
| | GND | 14 | GND | |
| | TX (keluar GPS) | 13 | PH3 UART5_RX | silang: TX → RX |
| | RX (masuk GPS) | 11 | PH2 UART5_TX | opsional, hanya untuk konfigurasi |
| | (EN / PPS) | — | — | EN biarkan/tarik ke VCC sesuai datasheet; PPS tidak dipakai |
| **Panic button** | kaki 1 | 29 | PI0 (line 256) | pull-up internal, ditekan = LOW |
| | kaki 2 | 30 | GND | |
| **MAX98357A** (VERIFIKASI) | VIN / GND | 2 atau 4 / 9 | 5V / GND | di punggung; 2 kabel speaker ke dada |
| | BCLK | 12 | PI1 | |
| | LRC | 35 | PI2 | |
| | DIN | 40 | PI3 | |
| **Daya** | regulator 5V 3A | port USB-C daya | — | bukan lewat header |
| **Hub USB-C** | modem 4G, Tenda U11, XIAO kamera | port USB-C data | — | cadangan suara: sound card USB + PAM8403 |

Overlay I2S bisa ikut mengambil PI0. Bila tombol panic mati setelah overlay aktif, pindahkan ke pin 32 (PI11) dan
isi `panic.line: 267`.

**Band (ESP32-C3 Super Mini):** MAX30102 SDA → GPIO5, SCL → GPIO6, 3V3, GND (VERIFIKASI).

Pin yang **tidak boleh** dipakai: 8/10 (PH0/PH1 UART0 = console debug `ttyS0`).
Pin cadangan bebas: 7 (PI13), 15/22 (PI5/PI6, TWI0/UART2), 16 (PI14), 18 (PH4), 27/28 (PI10/PI9, TWI2),
32 (PI11), 31 (PI15), 33 (PI12), 36 (PC12), 37 (PI16), 38 (PI4), SPI1 19/21/23/24/26.

## Overlay (sekali, butuh sudo)

`/boot/extlinux/extlinux.conf` — tambah baris setelah `FDT`:
```
FDTOVERLAYS /dtbs/allwinner/overlay/sun50i-h616-pi-i2c1.dtbo /dtbs/allwinner/overlay/sun50i-h616-ph-uart5.dtbo
```
Lalu `sudo reboot`.

## Verifikasi setelah reboot

```bash
ls -l /sys/class/i2c-adapter/          # TWI1 = 5002400.i2c = i2c-2 (terverifikasi 27-11-2026)
i2cdetect -y 2                         # harus ada 40 (INA219 terpasang)
ls -l /sys/class/tty/ttyS5/device      # harus -> .../5001400.serial (UART5 asli, bukan serial8250)
stty -F /dev/ttyS5 9600 raw -echo && timeout 5 cat /dev/ttyS5   # NMEA; tanpa -echo tty memantulkan data ke GPS → banjir "$GPTXT NMEA unknown msg"
gpioget -c gpiochip0 256               # panic: 1 = lepas, 0 = ditekan
bash deploy/check_i2s.sh               # dari folder sbc/: kartu suara MAX98357A
```
User harus di grup `gpio`, `i2c`, `uucp` (untuk `/dev/ttyS5`).
