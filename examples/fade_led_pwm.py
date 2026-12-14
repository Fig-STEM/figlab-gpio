"""Fade an LED up and down with pulse-width modulation (PWM).

GPIO.PWM switches the pin on and off 100 times a second; the duty cycle is
the percentage of each cycle it stays on, so 0 is off and 100 is full
brightness. Timing is done in software, so expect a little flicker.

Wiring: header pin 12 (BCM 18) -> 330 ohm resistor -> LED (+), LED (-) -> GND

Run:  python3 examples/fade_led_pwm.py     (Ctrl+C to stop)
"""

import os
import time

import FigLab.GPIO as GPIO

LED = 18
RUN_FOR = float(os.environ.get("FIGLAB_EXAMPLE_SECONDS", "0")) or None
STEP = 0.002 if RUN_FOR else 0.02  # seconds per brightness step

GPIO.setmode(GPIO.BCM)
GPIO.setup(LED, GPIO.OUT, initial=GPIO.LOW)
led = GPIO.PWM(LED, 100)  # 100 Hz
led.start(0)
start = time.monotonic()
try:
    while RUN_FOR is None or time.monotonic() - start < RUN_FOR:
        for duty in list(range(0, 101, 5)) + list(range(100, -1, -5)):
            led.ChangeDutyCycle(duty)
            time.sleep(STEP)
except KeyboardInterrupt:
    pass
finally:
    led.stop()
    GPIO.cleanup()
