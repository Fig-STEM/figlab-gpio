# Changelog

## 0.1.0 (unreleased)

Phase 1:

- RPi.GPIO-compatible `setmode`, `setup`, `input`, `output`, `cleanup`,
  `gpio_function`, `setwarnings`, constants and `RPI_INFO`.
- BCM and BOARD numbering, with BCM numbers at the same header positions on every board.
- Boards: Raspberry Pi 3 B/B+/A+, Zero 2 W, 4 B, 400, 5, 500; Orange Pi Zero 2W, 4 Pro.
- Board detection from the device tree, with `FIGLAB_GPIO_BOARD` / `configure()` overrides.
- libgpiod backends for the 1.x and 2.x Python APIs; explicit simulation backend.
- `board_info()`, `pin_info()`, `active_channels()`, `python -m FigLab.GPIO`.
- RPi.GPIO's keyword names (`add_event_detect(gpio=...)`), and its exception types
  and messages for every mistake, checked against RPi.GPIO 0.7.1's source.
- Boards added: Raspberry Pi 3 A+ and Raspberry Pi 500.
- Pins the board holds HIGH (`held_high`: the Pi's BCM 2/3, ten pins on the
  Orange Pi 4 Pro) warn on `PUD_DOWN` and are reported by `pin_info()`.
- Edge detection: `add_event_detect` (callbacks, `bouncetime`), `remove_event_detect`,
  `event_detected`, `add_event_callback`, `wait_for_edge`, on libgpiod 1.x and 2.x
  edge events and in the simulator.
- Software `GPIO.PWM` (`start`, `ChangeDutyCycle`, `ChangeFrequency`, `stop`), timed by
  a helper process with libgpiod 2.x so a busy program doesn't stretch the pulses;
  `stop()` finishes the pulse going out. Near each edge the helper takes 0.1 ms naps
  instead of one long sleep, so an idle board's deep CPU sleep doesn't make pulses late.
- Simulator: edge events and `connect(out, in)` to wire an output to an input.
- `python -m FigLab.GPIO walk inputs|outputs`: guided per-pin hardware test.
