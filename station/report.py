
import sqlite3
import os
import sys

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "station.db")

if not os.path.exists(DB_PATH):
    print("Database not found:", DB_PATH)
    sys.exit(1)

db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row

print("\n========== BIRD STATION REPORT ==========\n")

# Latest program runs
print("PROGRAM RUNS")

for row in db.execute(
    "SELECT * FROM runs ORDER BY id DESC LIMIT 5"
):
    print(dict(row))

# Latest visits
limit = 10

if len(sys.argv) > 2 and sys.argv[1] == "--visits":
    limit = int(sys.argv[2])

print(f"\nLATEST {limit} VISITS")

for row in db.execute(
    "SELECT * FROM visits ORDER BY id DESC LIMIT ?",
    (limit,)
):
    print(dict(row))

# Climate readings
print("\nLATEST CLIMATE READINGS")

for row in db.execute(
    "SELECT * FROM climate ORDER BY id DESC LIMIT 5"
):
    print(dict(row))

# Performance numbers
print("\nLATEST PERFORMANCE NUMBERS")

for row in db.execute(
    "SELECT * FROM numbers ORDER BY id DESC LIMIT 5"
):
    print(dict(row))

# Errors
print("\nLATEST ERRORS")

for row in db.execute(
    "SELECT * FROM errors ORDER BY id DESC LIMIT 10"
):
    print(dict(row))

db.close()
