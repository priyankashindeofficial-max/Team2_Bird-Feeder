"""
Bird feeder dashboard (localhost).

Reads everything we built today and shows it on one web page:
  * Pi camera (live picture)
  * Edge Impulse model  -> bird / no bird score for every frame
  * DHT11 on GPIO4      -> temperature and humidity
  * Pi health           -> CPU temperature, CPU load, memory, throttling

Run (from the Smart_Bird_Feeding_Station folder):
    venv/bin/python dashboard/app.py
Then open http://localhost:5000

Bird visits use the same rule as bird-station-test/station.py:
a visit starts when K of the last N scores are >= ON_THRESHOLD and ends
after END_AFTER scores in a row are below OFF_THRESHOLD.
"""

import argparse
import os
import sqlite3
import subprocess
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import cv2
import psutil
from flask import Flask, Response, jsonify, send_from_directory

# -----------------------------------------------------------------
# Settings
# -----------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
MODEL_PATH = ROOT / "models" / "team2_birdfeeder.eim"
DATA_DIR = HERE / "data"
VISIT_DIR = DATA_DIR / "visits"
DB_PATH = DATA_DIR / "dashboard.db"

CAMERA_SIZE = (640, 480)
CLASSIFY_INTERVAL = 1.0   # seconds between model runs
DHT_INTERVAL = 3.0        # DHT11 needs >= 2 s between reads
SYSTEM_INTERVAL = 5.0
CLIMATE_LOG_INTERVAL = 30.0

ON_THRESHOLD = 0.70
OFF_THRESHOLD = 0.40
K, N, END_AFTER = 2, 3, 2

HISTORY = 600             # points kept in memory per chart

VISIT_DIR.mkdir(parents=True, exist_ok=True)

# -----------------------------------------------------------------
# Shared state (written by worker threads, read by the web server)
# -----------------------------------------------------------------
lock = threading.Lock()
state = {
    "started": datetime.now().isoformat(timespec="seconds"),
    "camera": {"ok": False, "error": None, "fps": None},
    "model": {"ok": False, "error": None, "name": None, "labels": 0,
              "input": None, "last_ms": None, "avg_ms": None},
    "detection": {"bird": None, "no_bird": None, "top_label": None,
                  "is_bird": False, "visit_active": False,
                  "classified": 0, "bird_frames": 0, "time": None},
    "dht": {"ok": False, "error": None, "temperature": None,
            "humidity": None, "reads": 0, "errors": 0, "time": None},
    "system": {},
    "visits_total": 0,
}
history = {
    "bird": deque(maxlen=HISTORY),         # [unix_time, score]
    "temperature": deque(maxlen=HISTORY),
    "humidity": deque(maxlen=HISTORY),
}
latest_jpeg = None
frame_ready = threading.Condition()
stop_event = threading.Event()


# -----------------------------------------------------------------
# Database
# -----------------------------------------------------------------
def db_connect():
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def db_setup():
    with db_connect() as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS visits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            start TEXT, end TEXT, frames INTEGER, best_score REAL,
            temperature REAL, humidity REAL, image TEXT);
        CREATE TABLE IF NOT EXISTS climate (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT, temperature REAL, humidity REAL);
        """)
        state["visits_total"] = db.execute(
            "SELECT COUNT(*) FROM visits").fetchone()[0]


# -----------------------------------------------------------------
# Visit rule (hysteresis, same as station.py)
# -----------------------------------------------------------------
class VisitTracker:
    def __init__(self):
        self.recent = deque(maxlen=N)
        self.active = False
        self.start = None
        self.frames = 0
        self.best_score = 0.0
        self.best_frame = None
        self.low_count = 0

    def update(self, score, frame):
        if not self.active:
            self.recent.append(score >= ON_THRESHOLD)
            if len(self.recent) == N and sum(self.recent) >= K:
                self.active = True
                self.start = datetime.now().isoformat(timespec="seconds")
                self.frames, self.best_score = 0, 0.0
                self.best_frame, self.low_count = None, 0
                print("Bird visit started")

        if self.active:
            self.frames += 1
            if score > self.best_score:
                self.best_score, self.best_frame = score, frame.copy()
            self.low_count = self.low_count + 1 if score < OFF_THRESHOLD else 0
            if self.low_count >= END_AFTER:
                self.active = False
                self.recent.clear()
                self.save()

    def save(self):
        name = "visit_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".jpg"
        cv2.imwrite(str(VISIT_DIR / name), self.best_frame)
        with lock:
            t, h = state["dht"]["temperature"], state["dht"]["humidity"]
        with db_connect() as db:
            db.execute(
                "INSERT INTO visits (start, end, frames, best_score, "
                "temperature, humidity, image) VALUES (?,?,?,?,?,?,?)",
                (self.start, datetime.now().isoformat(timespec="seconds"),
                 self.frames, self.best_score, t, h, name))
        with lock:
            state["visits_total"] += 1
        print(f"Bird visit stored: {self.frames} frames, best {self.best_score:.2f}")


# -----------------------------------------------------------------
# Worker 1: camera + model
# -----------------------------------------------------------------
def camera_worker():
    global latest_jpeg
    runner = None
    try:
        from edge_impulse_linux.image import ImageImpulseRunner
        runner = ImageImpulseRunner(str(MODEL_PATH))
        info = runner.init()
        params = info["model_parameters"]
        with lock:
            state["model"].update(
                ok=True, name=f'{info["project"]["name"]} v{info["project"]["deploy_version"]}',
                labels=len(params["labels"]),
                input=f'{params["image_input_width"]}x{params["image_input_height"]}')
    except Exception as e:
        with lock:
            state["model"].update(ok=False, error=f"Model not loaded: {e}")

    try:
        from picamera2 import Picamera2
        cam = Picamera2()
        # "RGB888" in picamera2 gives a BGR array (what OpenCV expects)
        cam.configure(cam.create_video_configuration(
            main={"size": CAMERA_SIZE, "format": "RGB888"}))
        cam.start()
        time.sleep(1)
        with lock:
            state["camera"].update(ok=True, error=None)
    except Exception as e:
        with lock:
            state["camera"].update(ok=False, error=f"Camera not available: {e}")
        if runner:
            runner.stop()
        return

    tracker = VisitTracker()
    last_classify = 0.0
    frame_times = deque(maxlen=30)
    infer_times = deque(maxlen=30)

    try:
        while not stop_event.is_set():
            frame = cam.capture_array()
            frame_times.append(time.time())
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if ok:
                with frame_ready:
                    latest_jpeg = buf.tobytes()
                    frame_ready.notify_all()

            if runner and time.time() - last_classify >= CLASSIFY_INTERVAL:
                last_classify = time.time()
                t0 = time.perf_counter()
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                features, _ = runner.get_features_from_image_auto_studio_settings(rgb)
                result = runner.classify(features)
                ms = (time.perf_counter() - t0) * 1000
                infer_times.append(ms)

                scores = result["result"]["classification"]
                bird = float(scores.get("Bird", 0.0))
                top = max(scores, key=scores.get)
                tracker.update(bird, frame)

                with lock:
                    d = state["detection"]
                    d.update(bird=bird, no_bird=1.0 - bird, top_label=top,
                             is_bird=bird >= ON_THRESHOLD,
                             visit_active=tracker.active,
                             time=datetime.now().isoformat(timespec="seconds"))
                    d["classified"] += 1
                    d["bird_frames"] += int(bird >= ON_THRESHOLD)
                    state["model"]["last_ms"] = round(ms, 1)
                    state["model"]["avg_ms"] = round(sum(infer_times) / len(infer_times), 1)
                    history["bird"].append([time.time(), round(bird, 3)])

            if len(frame_times) > 1:
                span = frame_times[-1] - frame_times[0]
                with lock:
                    state["camera"]["fps"] = round((len(frame_times) - 1) / span, 1) if span else None
            time.sleep(0.05)
    except Exception as e:
        with lock:
            state["camera"].update(ok=False, error=f"Camera/model stopped: {e}")
    finally:
        cam.stop()
        if runner:
            runner.stop()


# -----------------------------------------------------------------
# Worker 2: DHT11 temperature / humidity
# -----------------------------------------------------------------
def dht_worker():
    try:
        import adafruit_dht
        import board
        sensor = adafruit_dht.DHT11(board.D4)
    except Exception as e:
        with lock:
            state["dht"].update(ok=False, error=f"DHT11 not available: {e}")
        return

    last_log = 0.0
    while not stop_event.is_set():
        try:
            t, h = sensor.temperature, sensor.humidity
            if t is None or h is None:
                raise RuntimeError("empty reading")
            now = time.time()
            with lock:
                state["dht"].update(ok=True, error=None, temperature=t, humidity=h,
                                    time=datetime.now().isoformat(timespec="seconds"))
                state["dht"]["reads"] += 1
                history["temperature"].append([now, t])
                history["humidity"].append([now, h])
            if now - last_log >= CLIMATE_LOG_INTERVAL:
                last_log = now
                with db_connect() as db:
                    db.execute("INSERT INTO climate (timestamp, temperature, humidity) "
                               "VALUES (?,?,?)",
                               (datetime.now().isoformat(timespec="seconds"), t, h))
        except RuntimeError as e:
            # DHT11 misses reads now and then; that is normal
            with lock:
                state["dht"]["errors"] += 1
                state["dht"]["error"] = str(e)
        stop_event.wait(DHT_INTERVAL)
    sensor.exit()


# -----------------------------------------------------------------
# Worker 3: Raspberry Pi health
# -----------------------------------------------------------------
def read_soc_temp():
    try:
        return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    except Exception:
        return None


def read_throttled():
    try:
        out = subprocess.check_output(["vcgencmd", "get_throttled"], text=True).strip()
        value = int(out.split("=")[1], 16)
        return {"raw": hex(value),
                "now_throttled": bool(value & 0x4),
                "now_undervoltage": bool(value & 0x1),
                "ever_throttled": bool(value & 0x40000),
                "ever_undervoltage": bool(value & 0x10000)}
    except Exception:
        return None


def system_worker():
    psutil.cpu_percent(interval=None)
    while not stop_event.is_set():
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        with lock:
            state["system"] = {
                "cpu_percent": psutil.cpu_percent(interval=None),
                "soc_temp": read_soc_temp(),
                "mem_used_percent": mem.percent,
                "mem_available_mb": round(mem.available / 1e6),
                "disk_free_gb": round(disk.free / 1e9, 1),
                "uptime_h": round((time.time() - psutil.boot_time()) / 3600, 1),
                "throttled": read_throttled(),
            }
        stop_event.wait(SYSTEM_INTERVAL)


# -----------------------------------------------------------------
# Web server
# -----------------------------------------------------------------
app = Flask(__name__)


@app.route("/")
def index():
    return send_from_directory(HERE, "index.html")


@app.route("/api/status")
def api_status():
    with lock:
        return jsonify(state=state, history={k: list(v) for k, v in history.items()})


@app.route("/api/visits")
def api_visits():
    with db_connect() as db:
        rows = db.execute("SELECT * FROM visits ORDER BY id DESC LIMIT 12").fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/visits/<path:name>")
def visit_image(name):
    return send_from_directory(VISIT_DIR, name)


@app.route("/video")
def video():
    def stream():
        while not stop_event.is_set():
            with frame_ready:
                frame_ready.wait(timeout=2)
                frame = latest_jpeg
            if frame:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
    return Response(stream(), mimetype="multipart/x-mixed-replace; boundary=frame")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1",
                        help="use 0.0.0.0 to open it from other computers")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    db_setup()
    for worker in (camera_worker, dht_worker, system_worker):
        threading.Thread(target=worker, daemon=True).start()

    print(f"Dashboard: http://localhost:{args.port}")
    try:
        app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    finally:
        stop_event.set()
        time.sleep(1)
