# Team 2 – Smart Bird Feeding Station

### Group Members

- Priyanka Shinde
- Dominic Uchenna Amalu
- Ifeanyi Nwogu
- Phat Duong
- Rodion Delierghiev

A Raspberry Pi bird feeder that watches the feeder with a camera, uses a
machine-learning model to decide **bird / no bird**, measures **temperature and
humidity**, and shows everything live on a **web dashboard**.

Built for the course *Embedded Systems & Edge Analytics*, University of Applied
Sciences Kufstein Tirol.

---

## Contents

- [What it does](#what-it-does)
- [Hardware](#hardware)
- [Repository layout](#repository-layout)
- [Setup on the Raspberry Pi](#setup-on-the-raspberry-pi)
- [Running the dashboard](#running-the-dashboard)
- [Other programs](#other-programs)
- [How bird visits are detected](#how-bird-visits-are-detected)
- [Stored data](#stored-data)
- [Known issues](#known-issues)
- [Further documentation](#further-documentation)

---

## What it does

| Part | What it measures | Where |
|---|---|---|
| Pi Camera (OV5647) | Live picture of the feeder, 640×480 | `dashboard/app.py` |
| Edge Impulse model | Bird score for one frame per second (96×96 image classifier) | `models/team2_birdfeeder.eim` |
| DHT11 sensor on GPIO4 | Air temperature (°C) and humidity (%) | `dashboard/app.py`, `station/test_dht.py` |
| Raspberry Pi itself | CPU temperature, CPU load, memory, disk, under-voltage/throttling | `dashboard/app.py` |

The dashboard combines all of these on one page and saves a photo every time a
bird visit ends.

## Hardware

- Raspberry Pi 3 Model B (64-bit Raspberry Pi OS, Bookworm)
- Raspberry Pi Camera Module v1 (OV5647) on the CSI connector
- DHT11 temperature/humidity sensor
- 5 V / 2.5 A power supply (see [Known issues](#known-issues))

DHT11 wiring:

| DHT11 pin | Raspberry Pi pin |
|---|---|
| VCC (+) | Pin 1 – 3.3 V |
| DATA (out) | Pin 7 – GPIO4 |
| GND (–) | Pin 6 – GND |

More details, including the optional SHT31 sensors, are in
[docs/hardware.md](docs/hardware.md).

## Repository layout

```
Smart_Bird_Feeding_Station/
├── dashboard/
│   ├── app.py              Web dashboard: camera + model + DHT11 + Pi health
│   └── index.html          Dashboard page (no internet needed, no external libraries)
├── models/
│   └── team2_birdfeeder.eim   Edge Impulse model for Linux aarch64 (Pi)
├── station/
│   ├── station.py          Station state machine (camera, motion gate, SHT31, SQLite log)
│   ├── report.py           Prints the latest rows from station/data/station.db
│   └── test_dht.py         Quick DHT11 test, prints a reading every 2 s
├── scripts/
│   ├── train_model.py      Alternative: train our own TFLite model (run on a laptop)
│   └── predict.py          Run that TFLite model on photos
├── tools/
│   └── camera_server.py    Camera-only live stream on port 8000
├── dataset/BIRD, dataset/NO_BIRD   Training photos for train_model.py (empty in git)
├── docs/                   Extra documentation
└── requirements.txt        Python packages installed with pip
```

## Setup on the Raspberry Pi

1. **Enable the camera and I2C** (I2C is only needed for the SHT31 sensors):

   ```bash
   sudo raspi-config        # Interface Options → enable I2C
   sudo reboot
   ```

   Check the camera works: `rpicam-hello -t 2000`

2. **System packages** (camera, OpenCV and Flask come from Raspberry Pi OS):

   ```bash
   sudo apt update
   sudo apt install -y python3-picamera2 python3-opencv python3-flask python3-venv git
   ```

3. **Clone the repository and create the virtual environment.**
   `--system-site-packages` is required so the venv can see `picamera2` and `cv2`:

   ```bash
   git clone https://github.com/priyankashindeofficial-max/Team2_Bird-Feeder.git Smart_Bird_Feeding_Station
   cd Smart_Bird_Feeding_Station
   python3 -m venv --system-site-packages venv
   venv/bin/pip install -r requirements.txt
   chmod +x models/team2_birdfeeder.eim
   ```

4. **Test the DHT11:**

   ```bash
   venv/bin/python station/test_dht.py
   ```

   You should see a temperature and humidity every 2 seconds. Some
   "Checksum did not validate" lines are normal for a DHT11.

## Running the dashboard

```bash
cd Smart_Bird_Feeding_Station
venv/bin/python dashboard/app.py
```

Then open **http://localhost:5000** in a browser.

- **Working through VS Code Remote-SSH:** VS Code forwards port 5000
  automatically. If it does not, open the **Ports** tab, click
  **Forward a Port** and enter `5000`. Then open http://localhost:5000 in Edge or
  Chrome on your laptop.
- **Opening it from another computer on the same network:**

  ```bash
  venv/bin/python dashboard/app.py --host 0.0.0.0
  ```

  Then open `http://<pi-ip-address>:5000` (find the address with `hostname -I`).
- Options: `--host` (default `127.0.0.1`), `--port` (default `5000`).
- Stop it with **Ctrl+C**.

The camera takes about 10–20 seconds to start; until then the camera card says
"Starting camera…".

### What the page shows

| Section | Content |
|---|---|
| Live camera | Video stream with frames per second |
| Bird detection | **Bird / No bird** verdict, bird and no-bird score, score bar with the 40 % / 70 % thresholds, top model label, frame counters |
| Tiles | Temperature, humidity (with share of good DHT11 reads), number of bird visits, model time per frame, Pi CPU temperature and load, memory |
| Charts | Bird score (last 10 min), temperature and humidity (last 30 min). Hover to see the exact value and time |
| Recent bird visits | Best photo of each visit with time, best score and temperature |
| Hardware status | Camera, model, DHT11, power (under-voltage), CPU throttling, disk, uptime |

The page refreshes every second. API endpoints, if you want the raw data:

| URL | Returns |
|---|---|
| `/api/status` | Current values and chart history (JSON) |
| `/api/visits` | Last 12 bird visits (JSON) |
| `/video` | MJPEG camera stream |
| `/visits/<file>` | Saved visit photo |

## Other programs

> Only **one** program can use the camera at a time. Stop the dashboard before
> running `station.py` or `camera_server.py`.

| Command | Purpose |
|---|---|
| `venv/bin/python station/station.py` | Station state machine: camera, motion detection, SHT31 sensors and logging to `station/data/station.db`. **Its classifier is still simulated** (random scores); the dashboard uses the real model. |
| `venv/bin/python station/report.py` | Prints the latest runs, visits, climate readings, performance numbers and errors from `station.db`. Use `--visits 20` to show more visits. |
| `venv/bin/python station/test_dht.py` | DHT11 test |
| `venv/bin/python tools/camera_server.py` | Camera-only stream at `http://<pi-ip-address>:8000` |
| `python scripts/train_model.py` | Train our own TFLite model on a laptop (see the file header) |
| `venv/bin/python scripts/predict.py test_images/` | Run that TFLite model on photos |

## How bird visits are detected

A single frame is not enough to count a visit, so the dashboard uses the same
rule as `station.py` (hysteresis):

- **Start:** at least **K = 2** of the last **N = 3** bird scores are ≥ **70 %**.
- **End:** **2** scores in a row are below **40 %**.
- When a visit ends, the frame with the highest bird score is saved as a JPEG
  together with the start/end time, number of frames, best score, temperature
  and humidity.

The thresholds are at the top of `dashboard/app.py` (`ON_THRESHOLD`,
`OFF_THRESHOLD`, `K`, `N`, `END_AFTER`).

## Stored data

The dashboard writes to `dashboard/data/` (not in git):

| File | Content |
|---|---|
| `dashboard.db` – table `visits` | id, start, end, frames, best_score, temperature, humidity, image |
| `dashboard.db` – table `climate` | timestamp, temperature, humidity (every 30 s) |
| `visits/visit_YYYYMMDD_HHMMSS.jpg` | Best photo of each visit |

Read them with Python, for example:

```bash
python3 -c "import sqlite3; db=sqlite3.connect('dashboard/data/dashboard.db'); print(db.execute('select * from visits order by id desc limit 5').fetchall())"
```

## Known issues

1. **Model labels.** The Edge Impulse model has 108 classes: `Bird` and 107
   classes called `no_bird_001`, `no_bird_002`, …. Each "no bird" image got its
   own label in Edge Impulse. The dashboard therefore uses the `Bird` score only
   (no bird = 1 − bird score). The "top label" can say `Bird` even when the bird
   score is low. **Fix:** in Edge Impulse, relabel all no-bird samples as one
   `no_bird` class, retrain and export a new `.eim`. See [docs/model.md](docs/model.md).
2. **Power supply.** The Pi reported under-voltage and CPU throttling
   (`get_throttled = 0x50005`). This slows down the model and makes DHT11 reads
   fail more often. Use the official 5 V / 2.5 A supply.
3. **DHT11 read failures.** While the camera is running, roughly 1 in 4 DHT11
   reads succeeds. The dashboard skips the failed reads and shows the last good
   value; the share of good reads is shown under the humidity tile.
4. **SHT31 sensors.** `station.py` expects two SHT31 sensors on I2C (0x44 and
   0x45). They were not connected during testing (I2C error 5).
5. **Flask development server.** Fine for a local dashboard; do not expose it to
   the internet.

## Further documentation

- [docs/hardware.md](docs/hardware.md) – wiring, sensors, checks
- [docs/model.md](docs/model.md) – the Edge Impulse model and how to update it
- [docs/troubleshooting.md](docs/troubleshooting.md) – common problems and fixes
