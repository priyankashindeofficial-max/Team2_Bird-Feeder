# Troubleshooting

| Problem | Cause and fix |
|---|---|
| Dashboard says **"Starting camera…"** for a long time | The camera needs 10–20 s on a Pi 3. If it never starts, another program is using the camera: stop `station.py`, `camera_server.py` or `rpicam-*` (`pgrep -af python`). |
| **"Camera not available: … Device or resource busy"** | Same as above: only one program can use the camera. |
| **"Model not loaded"** | Make the model executable: `chmod +x models/team2_birdfeeder.eim`. The model only runs on 64-bit Pi OS (`uname -m` must say `aarch64`). |
| `ModuleNotFoundError: picamera2` or `cv2` | The venv was created without `--system-site-packages`. Recreate it: `rm -rf venv && python3 -m venv --system-site-packages venv && venv/bin/pip install -r requirements.txt` |
| `ModuleNotFoundError: edge_impulse_linux` / `adafruit_dht` | `venv/bin/pip install -r requirements.txt` |
| DHT11 shows **"–"** or many missed reads | Check wiring (DATA on GPIO4, pin 7). Some failed reads ("Checksum did not validate", "A full buffer was not returned") are normal. Many failures usually mean a weak power supply or a busy CPU. |
| `station.py` logs **"SHT31 0x44 failed: [Errno 5] Input/output error"** | The SHT31 sensors are not connected or I2C is off. Check with `i2cdetect -y 1`. |
| Page does not open on the laptop | Port 5000 is not forwarded. In VS Code, open the **Ports** tab → **Forward a Port** → `5000`. Or start with `--host 0.0.0.0` and use the Pi's IP address. |
| **"Address already in use"** | The dashboard is already running. Find it with `pgrep -af dashboard/app.py` and stop it with `kill <pid>`. |
| Hardware status shows **under-voltage** | Use the official 5 V / 2.5 A power supply and a short, thick USB cable. |
