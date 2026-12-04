# Spider-Man Web Shooter
# Board: NodeMCU ESP8266 + MPU6050
# MPU6050: SDA -> D2/GPIO4, SCL -> D1/GPIO5, VCC -> 3V3, GND -> GND

import time
from machine import Pin, I2C
import moon
from mpu6050 import MPU6050

# -------- Change these three values --------
USER_TOKEN = "PASTE_YOUR_USER_TOKEN_HERE"
DEVICE_TOKEN = "PASTE_YOUR_DEVICE_TOKEN_HERE"
COMPONENT_ID = 1234  # Replace with your MoonIoT Text component ID
# -------------------------------------------

i2c = I2C(scl=Pin(5), sda=Pin(4), freq=400000)
sensor = MPU6050(i2c)

moon.connect()  # Uses the Wi-Fi already saved on the board
moon.setup(USER_TOKEN, DEVICE_TOKEN)

print("Keep the sensor still while it calibrates...")
sensor.calibrate()
print("Ready! Make a quick downward wrist flick to shoot a web.")

last_shot = time.ticks_ms() - 900

while True:
    if sensor.flick_detected(axis="y", sign=1, threshold=0.65):
        now = time.ticks_ms()
        if time.ticks_diff(now, last_shot) > 900:
            print("WEB SHOT!")
            print("MoonIoT event sent:", moon.send(COMPONENT_ID, "SHOOT"))
            last_shot = now
    time.sleep_ms(20)
