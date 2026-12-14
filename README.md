# FigLab.GPIO

GPIO for Raspberry Pi and Orange Pi boards with one API and one set of pin
numbers. It works like RPi.GPIO, and **BCM 17 is header pin 11 on every
supported board**, so a circuit and its code move between boards unchanged.

```python
import FigLab.GPIO as GPIO

GPIO.setmode(GPIO.BCM)
GPIO.setup(17, GPIO.OUT)
GPIO.output(17, GPIO.HIGH)
GPIO.cleanup()
```

Made by [Fig STEM, Inc.](https://github.com/Fig-STEM) for FigLab, and usable on its own
anywhere. MIT licensed.

> **3.3 V only.** Every supported board has 3.3 V GPIO. Connecting 5 V to a GPIO pin
> can destroy the board.

## Status

Version 0.1 covers the whole RPi.GPIO API: board detection, BCM and BOARD
numbering, digital input and output, pull-up/pull-down, edge detection
(`add_event_detect` with callbacks and `bouncetime`, `event_detected`,
`wait_for_edge`), software `GPIO.PWM`, cleanup, and state inspection, on real
hardware (libgpiod) or in simulation.

| Board | Board id | Status |
|---|---|---|
| Raspberry Pi 3 Model B / B+ / A+ | `raspberry-pi-3-b`, `raspberry-pi-3-b-plus`, `raspberry-pi-3-a-plus` | pin map verified against kernel sources; not yet run on hardware |
| Raspberry Pi Zero 2 W | `raspberry-pi-zero-2-w` | same |
| Raspberry Pi 4 Model B / 400 | `raspberry-pi-4-b`, `raspberry-pi-400` | same |
| Raspberry Pi 5 | `raspberry-pi-5` | partly tested on hardware: all lines found, pulls and edge detection work on every commonly used pin, loopback through a wire (outputs, edge detection, PWM) passes, input and output walks 28/28, servo PWM measured (Raspberry Pi OS kernel 6.18). Examples with a button and PIR not run yet |
| Raspberry Pi 500 | `raspberry-pi-500` | pin map verified against kernel sources (same header as the Pi 5); not yet run on hardware |
| Orange Pi Zero 2W | `orange-pi-zero-2w` | pin map partly checked on hardware (inputs and pulls); library not yet run on it |
| Orange Pi 4 Pro | `orange-pi-4-pro` | partly tested on hardware: all lines found, pulls work, every pin passes the input and output walks (vendor 6.6 kernel only). BCM 2, 3, 7–11, 14, 15, 22 are held HIGH by the board, so use `PUD_UP` there; BCM 7–11 can't power an LED wired to GND, so wire LEDs on them from 3.3 V and turn them on with LOW |

The automated tests use a simulated board and fake libgpiod bindings. They check the
library's logic, **not** that pins work on a board. Hardware results are recorded in
[docs/hardware-testing.md](https://github.com/Fig-STEM/figlab-gpio/blob/main/docs/hardware-testing.md) as boards pass that plan.

## Install

```bash
pip install figlab-gpio
```

On 64-bit Linux with Python 3.10+ this also installs the libgpiod bindings
(`gpiod`) from PyPI. Elsewhere (32-bit Raspberry Pi OS, Python 3.9), use your OS's
package; both its 1.x and 2.x APIs work:

```bash
sudo apt install python3-libgpiod
```

Your user needs access to `/dev/gpiochip*`. Raspberry Pi OS already gives it to
the `gpio` group. On other images, add a udev rule and join the group:

```bash
echo 'SUBSYSTEM=="gpio", KERNEL=="gpiochip*", GROUP="gpio", MODE="0660"' | sudo tee /etc/udev/rules.d/99-gpio.rules
```

```bash
sudo groupadd -f gpio && sudo usermod -aG gpio "$USER"
```

Then reboot, or log out and back in.

## Use

The API is RPi.GPIO's. Existing RPi.GPIO code only needs its import changed:

```python
import FigLab.GPIO as GPIO        # was: import RPi.GPIO as GPIO
```

The functions, their keyword names, the constants and their values, and the exception
types and messages for every mistake all match RPi.GPIO 0.7.1 (`tests/test_rpi_compat.py`
checks them). Code that catches `RuntimeError` or `ValueError`, or a person who knows
RPi.GPIO's error messages, sees the same thing. The few deliberate differences are listed
in [docs/architecture.md](https://github.com/Fig-STEM/figlab-gpio/blob/main/docs/architecture.md#differences-from-rpigpio).

```python
import FigLab.GPIO as GPIO

GPIO.setmode(GPIO.BCM)                               # or GPIO.BOARD for header pin numbers
GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)    # button to GND
GPIO.setup(17, GPIO.OUT, initial=GPIO.LOW)           # LED

try:
    while True:
        GPIO.output(17, GPIO.input(27) == GPIO.LOW)  # LED on while pressed
finally:
    GPIO.cleanup()
```

| Function | Notes |
|---|---|
| `setmode(GPIO.BCM \| GPIO.BOARD)`, `getmode()` | |
| `setup(channel, GPIO.IN, pull_up_down=...)` | `PUD_OFF` (default), `PUD_UP`, `PUD_DOWN`. `channel` may be a list. |
| `setup(channel, GPIO.OUT, initial=...)` | starts `LOW` when `initial` isn't given |
| `input(channel)` | `1`/`0`; works on outputs too (returns the driven level) |
| `output(channel, value)` | `channel` and `value` may be lists |
| `cleanup()`, `cleanup(channel)` | pins go back to inputs without pulls, then are released |
| `gpio_function(channel)` | `IN`, `OUT` or `UNKNOWN` (held by a driver or another program) |
| `setwarnings(False)` | |
| `GPIO.RPI_INFO`, `GPIO.VERSION` | |

FigLab additions:

| Function | |
|---|---|
| `board_info()` | detected board, GPIO chips, verification status, backend |
| `pin_info(channel)` | BCM/physical/SoC name, chip and line, functions, current state |
| `active_channels()` | channels this program has set up |
| `configure(board=..., backend=...)` | skip detection, or pick `"simulation"` |
| `simulator()` | drive inputs and read outputs of the simulated board |

Errors are specific and say what to do. They subclass the types RPi.GPIO raises, so
existing `except RuntimeError:` handlers still catch them:
`UnsupportedBoardError`, `ChannelInUseError` (names the program holding the pin),
`GPIOPermissionError`, `InvalidChannelError` (for example, "pin 2 is 5V, not a GPIO"),
`BackendUnavailableError`, `BoardMismatchError`, and `FeatureNotAvailableError`.

### Command line

```bash
python -m FigLab.GPIO info     # what board is this, which backend
python -m FigLab.GPIO pins     # header diagram for this board
python -m FigLab.GPIO check    # which lines are free / in use (changes nothing)
python -m FigLab.GPIO boards   # supported boards
python -m FigLab.GPIO walk inputs    # hardware test: touch a GND wire to each pin in turn
python -m FigLab.GPIO walk outputs   # hardware test: an LED on each pin in turn
```

### Without hardware

```bash
FIGLAB_GPIO_BACKEND=simulation python3 my_script.py
```

The simulation backend runs only when it is asked for. On an unsupported board,
FigLab.GPIO raises an error instead of simulating. In simulation, the board is
the one detected, or the one set with `FIGLAB_GPIO_BOARD` / `configure(board=...)`,
or a Raspberry Pi 4 by default.

```python
GPIO.configure(board="orange-pi-zero-2w", backend="simulation")
GPIO.setmode(GPIO.BCM)
GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)
GPIO.simulator().set_input(27, 0)      # press the button
assert GPIO.input(27) == 0
```

## Differences from RPi.GPIO

These come from using the Linux GPIO character device (the kernel's supported
interface) instead of RPi.GPIO's direct register access. Details are in
[docs/architecture.md](https://github.com/Fig-STEM/figlab-gpio/blob/main/docs/architecture.md#differences-from-rpigpio).

- **A pin belongs to one program at a time.** A second program that sets up the same
  pin gets `ChannelInUseError` naming the first, where RPi.GPIO warned and carried on.
- **Outputs start LOW** unless `initial=` is given. RPi.GPIO kept the pin's previous level.
- `gpio_function()` can't tell I2C from SPI from UART; it returns `UNKNOWN` for pins
  a driver holds.
- **Set pulls explicitly.** Default pulls at power-on differ between SoCs.
- **The same header positions carry different peripherals on each board.** For
  example, on the Orange Pi Zero 2W pins 8/10 are the serial console, and I2C/SPI
  bus numbers differ. See [docs/pin-tables.md](https://github.com/Fig-STEM/figlab-gpio/blob/main/docs/pin-tables.md).

## Documentation

- [docs/pin-tables.md](https://github.com/Fig-STEM/figlab-gpio/blob/main/docs/pin-tables.md): every pin on every board (generated from the code)
- [docs/architecture.md](https://github.com/Fig-STEM/figlab-gpio/blob/main/docs/architecture.md): research, design, and how pin maps are verified
- [docs/hardware-testing.md](https://github.com/Fig-STEM/figlab-gpio/blob/main/docs/hardware-testing.md): what has been tested on which board, and how to test
- [CONTRIBUTING.md](https://github.com/Fig-STEM/figlab-gpio/blob/main/CONTRIBUTING.md): development, and adding a board
- [examples/](https://github.com/Fig-STEM/figlab-gpio/tree/main/examples): LED, button, digital sensor, PWM fade
