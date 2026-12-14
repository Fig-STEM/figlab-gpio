"""Constants with the same values as RPi.GPIO 0.7, so code that stores or
compares them behaves identically."""

from __future__ import annotations

# Numbering modes
BOARD = 10
BCM = 11

# Directions
OUT = 0
IN = 1

# Levels
LOW = 0
HIGH = 1

# Pulls
PUD_OFF = 20
PUD_DOWN = 21
PUD_UP = 22

# Edges, for add_event_detect() and wait_for_edge()
RISING = 31
FALLING = 32
BOTH = 33

# gpio_function() results
SERIAL = 40
SPI = 41
I2C = 42
HARD_PWM = 43
UNKNOWN = -1
