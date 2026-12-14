"""Count button presses with event detection instead of polling.

GPIO.add_event_detect() watches the pin in the background and calls a
function on every press. bouncetime ignores the extra edges a button makes
for a few milliseconds as its contacts settle.

Wiring (same on every supported board):
    button: header pin 13 (BCM 27) <-> header pin 14 (GND)
    LED:    header pin 11 (BCM 17) -> 330 ohm resistor -> LED (+), LED (-) -> GND

Run:  python3 examples/button_events.py    (Ctrl+C to stop)
"""

import os
import threading
import time

import FigLab.GPIO as GPIO

BUTTON = 27
LED = 17
RUN_FOR = float(os.environ.get("FIGLAB_EXAMPLE_SECONDS", "0")) or None

presses = 0


def pressed(channel):
    """Runs on a background thread each time the button goes down."""
    global presses
    presses += 1
    print(f"press {presses} on channel {channel}")
    GPIO.output(LED, presses % 2)  # each press toggles the LED


GPIO.setmode(GPIO.BCM)
GPIO.setup(BUTTON, GPIO.IN, pull_up_down=GPIO.PUD_UP)  # pressed = LOW
GPIO.setup(LED, GPIO.OUT, initial=GPIO.LOW)
GPIO.add_event_detect(BUTTON, GPIO.FALLING, callback=pressed, bouncetime=50)

if GPIO.board_info()["simulated"]:
    def press_a_few_times():  # pretend someone presses the button 3 times
        for _ in range(3):
            GPIO.simulator().set_input(BUTTON, 0)
            time.sleep(0.06)
            GPIO.simulator().set_input(BUTTON, None)
            time.sleep(0.06)
    threading.Thread(target=press_a_few_times, daemon=True).start()

print("Press the button. Ctrl+C to stop.")
try:
    if RUN_FOR is None:
        while True:
            time.sleep(1)
    else:
        time.sleep(RUN_FOR + 0.4)
except KeyboardInterrupt:
    pass
finally:
    GPIO.cleanup()
    print(f"{presses} presses")
