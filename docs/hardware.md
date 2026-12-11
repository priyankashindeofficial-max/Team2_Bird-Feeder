# Hardware

## Parts

| Part | Notes |
|---|---|
| Raspberry Pi 3 Model B | 1 GB RAM, Raspberry Pi OS 64-bit (Bookworm) |
| Camera Module v1 (OV5647) | CSI ribbon cable, blue side facing the Ethernet port |
| DHT11 | Temperature 0–50 °C (±2 °C), humidity 20–90 % (±5 %), one reading per 2 s at most |
| SHT31 ×2 (optional) | Used by `station/station.py` for inside/outside climate over I2C |
| Power supply | 5 V / 2.5 A, official Pi supply recommended |

## DHT11 wiring

```
DHT11            Raspberry Pi header
-----            -------------------
VCC  (+)  ─────  Pin 1   3.3 V
DATA      ─────  Pin 7   GPIO4
GND  (–)  ─────  Pin 6   GND
```

Most DHT11 boards (3-pin modules) already have a pull-up resistor. A bare 4-pin
DHT11 needs a 10 kΩ resistor between DATA and 3.3 V.

The code reads the sensor with `adafruit_dht.DHT11(board.D4)`. To use another
pin, change `board.D4` in `dashboard/app.py` and `station/test_dht.py`.

Check the pin state:

```bash
pinctrl get 4
```

## SHT31 wiring (optional, for station.py)

```
SHT31            Raspberry Pi header
-----            -------------------
VIN       ─────  Pin 1   3.3 V
GND       ─────  Pin 9   GND
SCL       ─────  Pin 5   GPIO3 (SCL)
SDA       ─────  Pin 3   GPIO2 (SDA)
ADDR      ─────  GND → address 0x44 (sensor 1, inside)
                 3.3 V → address 0x45 (sensor 2, outside)
```

Enable I2C (`sudo raspi-config` → Interface Options → I2C) and check that the
sensors are found:

```bash
sudo apt install -y i2c-tools
i2cdetect -y 1          # should show 44 and 45
```

## Camera check

```bash
rpicam-hello -t 2000              # preview for 2 s
rpicam-still -o test.jpg          # take a photo
```

## Power check

```bash
vcgencmd get_throttled
```

| Value | Meaning |
|---|---|
| `0x0` | Everything fine |
| bit 0 (`0x1`) | Under-voltage **now** |
| bit 2 (`0x4`) | CPU throttled **now** |
| bit 16 (`0x10000`) | Under-voltage happened since boot |
| bit 18 (`0x40000`) | Throttling happened since boot |

During testing we saw `0x50005` (under-voltage and throttling, now and since
boot). The dashboard shows this on the **Hardware status** card.
