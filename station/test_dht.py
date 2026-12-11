import time
import board
import adafruit_dht

dht = adafruit_dht.DHT11(board.D4)

success_count = 0
error_count = 0

try:
    while True:
        try:
            temperature = dht.temperature
            humidity = dht.humidity

            success_count += 1

            print(f"Temperature: {temperature} °C")
            print(f"Humidity: {humidity} %")
            print(f"Successful readings: {success_count}")
            print(f"Errors: {error_count}")
            print("----------------------")

        except RuntimeError as error:
            error_count += 1
            print(f"Sensor reading error: {error}")

        time.sleep(2)

except KeyboardInterrupt:
    print("\nTesting stopped.")
    print("Successful readings:", success_count)
    print("Total errors:", error_count)

finally:
    dht.exit()