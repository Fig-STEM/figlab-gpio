"""Blink an LED.

Wiring (same on every supported board):
    header pin 11 (BCM 17) -> 330 ohm resistor -> LED long leg (+)
    LED short leg (-) -> header pin 9 (GND)

Run:  python3 examples/blink_led.py        (Ctrl+C to stop)
Without a board:  FIGLAB_GPIO_BACKEND=simulation python3 examples/blink_led.py
"""

import os
import time

import FigLab.GPIO as GPIO

LED = 17  # BCM number
RUN_FOR = float(os.environ.get("FIGLAB_EXAMPLE_SECONDS", "0")) or None  # None = forever

GPIO.setmode(GPIO.BCM)
GPIO.setup(LED, GPIO.OUT, initial=GPIO.LOW)
print(f"Blinking BCM {LED} on {GPIO.board_info()['name']}. Ctrl+C to stop.")

start = time.monotonic()
try:
    while RUN_FOR is None or time.monotonic() - start < RUN_FOR:
        GPIO.output(LED, GPIO.HIGH)
        time.sleep(0.1 if RUN_FOR else 0.5)
        GPIO.output(LED, GPIO.LOW)
        time.sleep(0.1 if RUN_FOR else 0.5)
except KeyboardInterrupt:
    pass
finally:
    GPIO.cleanup()
