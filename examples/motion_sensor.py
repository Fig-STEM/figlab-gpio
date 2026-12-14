"""Read a digital sensor (HC-SR501 PIR motion sensor, or any 3.3 V digital output).

Wiring (same on every supported board):
    sensor VCC -> header pin 2 (5V)    sensor GND -> header pin 6 (GND)
    sensor OUT -> header pin 16 (BCM 23)

The HC-SR501 runs on 5 V but its OUT pin is 3.3 V, so it is safe for the
header. Never connect a 5 V signal to a GPIO pin: these boards are 3.3 V only.

Run:  python3 examples/motion_sensor.py    (Ctrl+C to stop)
"""

import os
import time

import FigLab.GPIO as GPIO

SENSOR = 23
RUN_FOR = float(os.environ.get("FIGLAB_EXAMPLE_SECONDS", "0")) or None

GPIO.setmode(GPIO.BCM)
GPIO.setup(SENSOR, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)

info = GPIO.pin_info(SENSOR)
print(f"Watching BCM {SENSOR} (header pin {info['physical']}, {info['soc_name']}).")

start = time.monotonic()
last = None
try:
    while RUN_FOR is None or time.monotonic() - start < RUN_FOR:
        if GPIO.board_info()["simulated"]:
            GPIO.simulator().set_input(SENSOR, int(time.monotonic() * 10) % 2)
        level = GPIO.input(SENSOR)
        if level != last:
            print(time.strftime("%H:%M:%S"), "motion" if level else "still")
            last = level
        time.sleep(0.05)
except KeyboardInterrupt:
    pass
finally:
    GPIO.cleanup()
