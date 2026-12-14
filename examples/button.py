"""Light an LED while a button is pressed.

Wiring (same on every supported board):
    button: header pin 13 (BCM 27) <-> header pin 14 (GND)
            (the internal pull-up keeps the pin HIGH until the button pulls it LOW)
    LED:    header pin 11 (BCM 17) -> 330 ohm resistor -> LED (+), LED (-) -> GND

Run:  python3 examples/button.py           (Ctrl+C to stop)
"""

import os
import time

import FigLab.GPIO as GPIO

BUTTON = 27
LED = 17
RUN_FOR = float(os.environ.get("FIGLAB_EXAMPLE_SECONDS", "0")) or None

GPIO.setmode(GPIO.BCM)
GPIO.setup(BUTTON, GPIO.IN, pull_up_down=GPIO.PUD_UP)
GPIO.setup(LED, GPIO.OUT, initial=GPIO.LOW)

if GPIO.board_info()["simulated"]:
    GPIO.simulator().set_input(BUTTON, 0)  # pretend someone is pressing it

print("Press the button. Ctrl+C to stop.")
start = time.monotonic()
was_pressed = None
try:
    while RUN_FOR is None or time.monotonic() - start < RUN_FOR:
        pressed = GPIO.input(BUTTON) == GPIO.LOW  # pull-up: pressed reads LOW
        GPIO.output(LED, pressed)
        if pressed != was_pressed:
            print("pressed" if pressed else "released")
            was_pressed = pressed
        time.sleep(0.02)  # polling every 20 ms also skips most switch bounce
except KeyboardInterrupt:
    pass
finally:
    GPIO.cleanup()
