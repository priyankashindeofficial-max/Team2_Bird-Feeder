
import os
import time
import random
import sqlite3
import subprocess
import shutil
from enum import Enum
from collections import deque
from datetime import datetime

import cv2
from picamera2 import Picamera2
from smbus2 import SMBus, i2c_msg


# =====================================================
# 1. CONFIGURATION
# =====================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
IMAGE_DIR = os.path.join(DATA_DIR, "images")
DB_PATH = os.path.join(DATA_DIR, "station.db")

os.makedirs(IMAGE_DIR, exist_ok=True)

FRAME_INTERVAL = 1.0
CLIMATE_INTERVAL = 30.0
REPORT_INTERVAL = 60.0

# 0 means run continuously until Ctrl+C
RUN_DURATION = 0

# Motion detection
MOTION_THRESHOLD = 500

# Bird event detection
ON_THRESHOLD = 0.70
OFF_THRESHOLD = 0.40
K = 2
N = 3
END_AFTER = 2

# SHT31 addresses
SENSOR_ADDRESSES = [0x44, 0x45]

# Camera
CAMERA_SIZE = (1280, 720)

# Recovery
RETRY_SECONDS = 3


# =====================================================
# 2. STATE DEFINITIONS
# =====================================================

class State(Enum):
    IDLE = "IDLE"
    ACQUIRE = "ACQUIRE"
    GATE = "GATE"
    CLASSIFY = "CLASSIFY"
    DECIDE = "DECIDE"
    STORE = "STORE"
    CLIMATE = "CLIMATE"
    ERROR = "ERROR"


state = State.IDLE


def transition(new_state):
    global state

    if state != new_state:
        print(f"{state.value} -> {new_state.value}")
        state = new_state


# =====================================================
# 3. DATABASE
# =====================================================

db = sqlite3.connect(DB_PATH, timeout=10)
db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA foreign_keys=ON")


def create_tables():

    db.executescript("""
    CREATE TABLE IF NOT EXISTS runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        start TEXT,
        mode TEXT,
        model_file TEXT,
        code_version TEXT,
        settings TEXT
    );

    CREATE TABLE IF NOT EXISTS visits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        start TEXT,
        end TEXT,
        frames INTEGER,
        best_score REAL,
        species TEXT,
        t_in REAL,
        rh_in REAL,
        t_out REAL,
        rh_out REAL,
        image TEXT,
        checked TEXT
    );

    CREATE TABLE IF NOT EXISTS climate (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT,
        t_in REAL,
        rh_in REAL,
        t_out REAL,
        rh_out REAL
    );

    CREATE TABLE IF NOT EXISTS numbers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT,
        frames INTEGER,
        motion INTEGER,
        classified INTEGER,
        visits INTEGER,
        errors INTEGER,
        avg_acquire_ms REAL,
        max_acquire_ms REAL,
        avg_gate_ms REAL,
        max_gate_ms REAL,
        avg_classify_ms REAL,
        max_classify_ms REAL,
        cpu_percent REAL,
        soc_temp REAL,
        throttled TEXT,
        free_mb REAL
    );

    CREATE TABLE IF NOT EXISTS errors (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT,
        state TEXT,
        message TEXT
    );
    """)

    db.commit()


create_tables()


def git_version():

    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=BASE_DIR,
            stderr=subprocess.DEVNULL,
            text=True
        ).strip()
    except Exception:
        return "unknown"


RUN_ID = db.execute("""
    INSERT INTO runs (start, mode, model_file, code_version, settings)
    VALUES (?, ?, ?, ?, ?)
""", (
    datetime.now().isoformat(),
    "gated",
    "simulated",
    git_version(),
    f"ON={ON_THRESHOLD}, OFF={OFF_THRESHOLD}, K={K}, N={N}"
)).lastrowid

db.commit()


# =====================================================
# 4. ERROR LOGGING
# =====================================================

error_count = 0


def log_error(message):

    global error_count

    error_count += 1

    print("ERROR:", message)

    db.execute("""
        INSERT INTO errors (timestamp, state, message)
        VALUES (?, ?, ?)
    """, (
        datetime.now().isoformat(),
        state.value,
        str(message)
    ))

    db.commit()


# =====================================================
# 5. REAL CAMERA
# =====================================================

camera = None


def start_camera():

    global camera

    if camera is not None:
        return

    print("Starting Raspberry Pi camera...")

    camera = Picamera2()

    camera.configure(
        camera.create_video_configuration(
            main={
                "size": CAMERA_SIZE,
                "format": "BGR888"
            }
        )
    )

    camera.start()
    time.sleep(2)

    print("Camera started successfully")


def acquire_image():

    global camera

    if camera is None:
        start_camera()

    frame = camera.capture_array()

    if frame is None or frame.size == 0:
        raise RuntimeError("Camera image unavailable")

    return frame


# =====================================================
# 6. REAL MOTION GATE
# =====================================================

previous_gray = None


def motion_gate(frame):

    global previous_gray

    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    gray = cv2.GaussianBlur(gray, (21, 21), 0)

    if previous_gray is None:
        previous_gray = gray
        return False

    difference = cv2.absdiff(previous_gray, gray)

    _, threshold = cv2.threshold(
        difference, 25, 255, cv2.THRESH_BINARY
    )

    changed_pixels = cv2.countNonZero(threshold)

    previous_gray = gray

    detected = changed_pixels > MOTION_THRESHOLD

    print(
        f"Motion pixels: {changed_pixels}, "
        f"Motion: {detected}"
    )

    return detected


# =====================================================
# 7. SIMULATED CLASSIFIER
# =====================================================

class SimulatedClassifier:

    def __init__(self):
        self.bird_present = False

    def scores(self, frame):

        if self.bird_present:

            if random.random() < 0.15:
                self.bird_present = False

        else:

            if random.random() < 0.05:
                self.bird_present = True

        if self.bird_present:
            bird = random.uniform(0.60, 1.0)
        else:
            bird = random.uniform(0.0, 0.50)

        return {
            "bird": bird,
            "no_bird": 1.0 - bird
        }


model = SimulatedClassifier()


def classify(frame):

    scores = model.scores(frame)

    return scores["bird"]


# =====================================================
# 8. SHT31 SENSOR COMMUNICATION
# =====================================================

bus = None


def crc8(data):

    crc = 0xFF

    for value in data:

        crc ^= value

        for _ in range(8):

            if crc & 0x80:
                crc = ((crc << 1) ^ 0x31) & 0xFF
            else:
                crc = (crc << 1) & 0xFF

    return crc


def read_sht31(address):

    global bus

    if bus is None:
        bus = SMBus(1)

    # High repeatability, no clock stretching
    write = i2c_msg.write(address, [0x24, 0x00])

    bus.i2c_rdwr(write)

    time.sleep(0.020)

    read = i2c_msg.read(address, 6)

    bus.i2c_rdwr(read)

    data = list(read)

    if crc8(data[0:2]) != data[2]:
        raise RuntimeError("Temperature CRC error")

    if crc8(data[3:5]) != data[5]:
        raise RuntimeError("Humidity CRC error")

    raw_temperature = (data[0] << 8) | data[1]
    raw_humidity = (data[3] << 8) | data[4]

    temperature = -45 + 175 * raw_temperature / 65535
    humidity = 100 * raw_humidity / 65535

    return temperature, humidity


def read_climate():

    readings = []

    for address in SENSOR_ADDRESSES:

        try:

            temperature, humidity = read_sht31(address)

            print(
                f"SHT31 {hex(address)}: "
                f"{temperature:.2f} C, "
                f"{humidity:.2f}%"
            )

            readings.append((temperature, humidity))

        except Exception as error:

            log_error(
                f"SHT31 {hex(address)} failed: {error}"
            )

            readings.append((None, None))

    return readings


def store_climate(readings):

    first = readings[0]
    second = readings[1]

    db.execute("""
        INSERT INTO climate (
            timestamp, t_in, rh_in, t_out, rh_out
        )
        VALUES (?, ?, ?, ?, ?)
    """, (
        datetime.now().isoformat(),
        first[0], first[1],
        second[0], second[1]
    ))

    db.commit()


# =====================================================
# 9. VISIT VARIABLES AND EVENT RULE
# =====================================================

visit_active = False
visit_start = None
visit_frames = 0
best_score = 0.0
best_image = None
low_score_count = 0
positive_history = deque(maxlen=N)

visit_count = 0
last_climate_readings = [
    (None, None),
    (None, None)
]


def decide_visit(score, frame):

    global visit_active
    global visit_start
    global visit_frames
    global best_score
    global best_image
    global low_score_count
    global visit_count

    if not visit_active:

        positive_history.append(score >= ON_THRESHOLD)

        positive_count = sum(positive_history)

        if len(positive_history) == N and positive_count >= K:

            visit_active = True

            visit_start = datetime.now().isoformat()

            visit_frames = 0
            low_score_count = 0
            best_score = 0.0
            best_image = None

            print("BIRD VISIT STARTED")

    if visit_active:

        visit_frames += 1

        if score > best_score:

            best_score = score
            best_image = frame.copy()

        if score < OFF_THRESHOLD:
            low_score_count += 1
        else:
            low_score_count = 0

        if low_score_count >= END_AFTER:

            visit_active = False

            transition(State.STORE)


# =====================================================
# 10. STORE COMPLETED VISIT
# =====================================================

def store_visit():

    global visit_count
    global visit_frames
    global positive_history
    global best_image

    if best_image is None:
        raise RuntimeError("No best image available")

    visit_count += 1

    image_name = (
        "visit_" +
        datetime.now().strftime("%Y%m%d_%H%M%S") +
        ".jpg"
    )

    image_path = os.path.join(IMAGE_DIR, image_name)

    if not cv2.imwrite(image_path, best_image):
        raise RuntimeError("Could not save visit image")

    t_in, rh_in = last_climate_readings[0]
    t_out, rh_out = last_climate_readings[1]

    db.execute("""
        INSERT INTO visits (
            start, end, frames, best_score,
            species, t_in, rh_in, t_out, rh_out,
            image, checked
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        visit_start,
        datetime.now().isoformat(),
        visit_frames,
        best_score,
        "unknown",
        t_in, rh_in,
        t_out, rh_out,
        image_path,
        None
    ))

    db.commit()

    print(
        f"VISIT {visit_count} STORED: "
        f"{visit_frames} frames, "
        f"best score {best_score:.2f}"
    )

    visit_frames = 0
    best_score = 0.0
    best_image = None
    low_score_count = 0
    positive_history.clear()


# =====================================================
# 11. PERFORMANCE MEASUREMENT
# =====================================================

frame_count = 0
motion_count = 0
classified_count = 0

stage_times = {
    "acquire": [],
    "gate": [],
    "classify": []
}


def measure_stage(name, start):

    elapsed = (time.perf_counter() - start) * 1000

    stage_times[name].append(elapsed)


def average(values):

    return sum(values) / len(values) if values else 0.0


def maximum(values):

    return max(values) if values else 0.0


def system_metrics():

    free_mb = None
    soc_temp = None
    throttled = "unknown"
    cpu_percent = None

    try:

        with open("/proc/meminfo") as file:
            for line in file:

                if line.startswith("MemAvailable:"):
                    free_mb = int(line.split()[1]) / 1024
                    break

    except Exception:
        pass

    try:

        result = subprocess.check_output(
            ["vcgencmd", "measure_temp"],
            text=True,
            stderr=subprocess.DEVNULL
        )

        soc_temp = float(
            result.split("=")[1].split("'")[0]
        )

    except Exception:
        pass

    try:

        result = subprocess.check_output(
            ["vcgencmd", "get_throttled"],
            text=True,
            stderr=subprocess.DEVNULL
        ).strip()

        throttled = result

    except Exception:
        pass

    try:

        import psutil
        cpu_percent = psutil.cpu_percent(interval=None)

    except Exception:
        pass

    return cpu_percent, soc_temp, throttled, free_mb


def store_numbers():

    cpu, temperature, throttled, free_mb = system_metrics()

    def avg(name):
        return average(stage_times[name])

    def maximum_ms(name):
        return maximum(stage_times[name])

    db.execute("""
        INSERT INTO numbers (
            timestamp, frames, motion, classified,
            visits, errors,
            avg_acquire_ms, max_acquire_ms,
            avg_gate_ms, max_gate_ms,
            avg_classify_ms, max_classify_ms,
            cpu_percent, soc_temp, throttled, free_mb
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        datetime.now().isoformat(),
        frame_count,
        motion_count,
        classified_count,
        visit_count,
        error_count,
        avg("acquire"),
        maximum_ms("acquire"),
        avg("gate"),
        maximum_ms("gate"),
        avg("classify"),
        maximum_ms("classify"),
        cpu,
        temperature,
        throttled,
        free_mb
    ))

    db.commit()

    print("Performance numbers stored")

    for values in stage_times.values():
        values.clear()


# =====================================================
# 12. MAIN STATE MACHINE
# =====================================================

print("\nSMART BIRD STATION STARTED")
print("Classifier: SIMULATED")
print("Camera: REAL Raspberry Pi camera")
print("Sensors: SHT31 x 2")
print("Database:", DB_PATH)

start_time = time.monotonic()

last_frame = start_time - FRAME_INTERVAL
last_climate = start_time - CLIMATE_INTERVAL
last_report = start_time + REPORT_INTERVAL

frame = None
motion_detected = False
bird_score = 0.0
retry_at = 0.0

try:

    while True:

        now = time.monotonic()

        if RUN_DURATION > 0 and now - start_time >= RUN_DURATION:
            break

        try:

            # -----------------------------------------
            # IDLE
            # -----------------------------------------

            if state == State.IDLE:

                if now - last_climate >= CLIMATE_INTERVAL:

                    transition(State.CLIMATE)

                elif now - last_frame >= FRAME_INTERVAL:

                    last_frame = now
                    transition(State.ACQUIRE)

                else:

                    time.sleep(0.005)

            # -----------------------------------------
            # CLIMATE
            # -----------------------------------------

            elif state == State.CLIMATE:

                last_climate_readings = read_climate()

                store_climate(last_climate_readings)

                last_climate = time.monotonic()

                transition(State.IDLE)

            # -----------------------------------------
            # ACQUIRE
            # -----------------------------------------

            elif state == State.ACQUIRE:

                t = time.perf_counter()

                frame = acquire_image()

                measure_stage("acquire", t)

                frame_count += 1

                transition(State.GATE)

            # -----------------------------------------
            # GATE
            # -----------------------------------------

            elif state == State.GATE:

                t = time.perf_counter()

                motion_detected = motion_gate(frame)

                measure_stage("gate", t)

                if motion_detected:
                    motion_count += 1

                if motion_detected or visit_active:

                    transition(State.CLASSIFY)

                else:

                    print("No motion: classifier skipped")

                    transition(State.IDLE)

            # -----------------------------------------
            # CLASSIFY
            # -----------------------------------------

            elif state == State.CLASSIFY:

                t = time.perf_counter()

                bird_score = classify(frame)

                measure_stage("classify", t)

                classified_count += 1

                print(f"Bird score: {bird_score:.2f}")

                transition(State.DECIDE)

            # -----------------------------------------
            # DECIDE
            # -----------------------------------------

            elif state == State.DECIDE:

                decide_visit(bird_score, frame)

                if state == State.DECIDE:
                    transition(State.IDLE)

            # -----------------------------------------
            # STORE
            # -----------------------------------------

            elif state == State.STORE:

                store_visit()

                transition(State.IDLE)

            # -----------------------------------------
            # ERROR
            # -----------------------------------------

            elif state == State.ERROR:

                if time.monotonic() >= retry_at:

                    print("Attempting recovery...")

                    transition(State.IDLE)

                else:

                    time.sleep(0.1)

            # -----------------------------------------
            # PERFORMANCE REPORT
            # -----------------------------------------

            if time.monotonic() >= last_report:

                store_numbers()

                last_report = (
                    time.monotonic() + REPORT_INTERVAL
                )

        except Exception as error:

            log_error(error)

            if camera is not None:

                try:
                    camera.stop()
                    camera.close()
                except Exception:
                    pass

                camera = None

            retry_at = time.monotonic() + RETRY_SECONDS

            transition(State.ERROR)

except KeyboardInterrupt:

    print("\nStation stopped by user")

finally:

    print("Shutting down station...")

    if camera is not None:

        try:
            camera.stop()
            camera.close()
        except Exception:
            pass

    if bus is not None:
        bus.close()

    db.commit()
    db.close()

    print("Database closed")
    print("Station stopped safely")
