# MPU6050 helper for the Spider-Man Web Shooter.
# Students do not need to modify this file for normal use.

import time

class MPU6050:
    def __init__(self, i2c, address=0x68):
        self.i2c = i2c
        self.address = address
        self.i2c.writeto_mem(self.address, 0x6B, b"\x00")  # Wake sensor
        time.sleep_ms(100)
        self.i2c.writeto_mem(self.address, 0x1C, b"\x00")  # +/- 2g range
        self.baseline = [0.0, 0.0, 0.0]
        self.previous_trigger = False

    def read_accel_g(self):
        data = self.i2c.readfrom_mem(self.address, 0x3B, 6)
        values = []
        for index in range(0, 6, 2):
            raw = (data[index] << 8) | data[index + 1]
            if raw > 32767:
                raw -= 65536
            values.append(raw / 16384.0)
        return values

    def calibrate(self, samples=60):
        totals = [0.0, 0.0, 0.0]
        for _ in range(samples):
            reading = self.read_accel_g()
            for axis in range(3):
                totals[axis] += reading[axis]
            time.sleep_ms(20)
        self.baseline = [value / samples for value in totals]

    def flick_detected(self, axis="y", sign=1, threshold=0.65):
        axis_index = {"x": 0, "y": 1, "z": 2}[axis]
        reading = self.read_accel_g()
        change = (reading[axis_index] - self.baseline[axis_index]) * sign
        triggered = change >= threshold
        new_flick = triggered and not self.previous_trigger
        self.previous_trigger = triggered
        return new_flick
