# Architecture

## Research summary (December 2026)

| Library | License | Interface | Why it isn't enough alone |
|---|---|---|---|
| RPi.GPIO 0.7.1 | MIT | BCM283x registers via `/dev/gpiomem` | Raspberry Pi only, and not the Pi 5 (its header is on the RP1 chip) |
| rpi-lgpio 0.6 | BSD-3-Clause | RPi.GPIO API on lgpio (character device) | Uses the BCM number as the line offset on a Pi GPIO chip. On Allwinner boards the header lines are other offsets, often on another chip. |
| OPi.GPIO 0.5.2 | MIT | sysfs `/sys/class/gpio` | sysfs GPIO is deprecated and often disabled, and it has no maps for the Zero 2W or 4 Pro |
| lgpio | Unlicense | character device (C library) | Raspberry Pi focused, no Allwinner pin maps |
| libgpiod + Python bindings | LGPL-2.1-or-later | the kernel's GPIO character device | Generic: knows chips and lines, not header pins or BCM numbers |
| WiringOP | LGPL-3.0 (C) | `/dev/mem` + tables | C only, but its tables are Orange Pi's own header maps |

Conclusions:

- **libgpiod is the hardware layer.** It's the kernel's supported user-space GPIO
  interface, it works on every board here, and it supports pull-up/down (Linux 5.5+)
  and edge events. Two Python APIs are in use:
  - **2.x** (`gpiod` on PyPI; Debian trixie and later): `LineSettings`,
    `request_lines()`.
  - **1.x** (`python3-libgpiod` 1.6 on Raspberry Pi OS bookworm and Ubuntu 24.04):
    `chip.get_line(n).request(type=..., flags=...)`.

  FigLab.GPIO supports both, behind one backend interface.
- **The missing piece is the pin map.** Header position → GPIO chip → line offset,
  for each board. That is what FigLab.GPIO adds, along with RPi.GPIO's API on top.
- **No code is copied** from RPi.GPIO, rpi-lgpio, OPi.GPIO or WiringOP. RPi.GPIO's
  constant values and error messages are kept for compatibility. WiringOP's tables
  are used as *data* to check the Orange Pi pin maps, and are cited in the board
  modules and tests.
- libgpiod is LGPL: FigLab.GPIO (MIT) only imports it at run time and doesn't
  include or modify it.

## Layout

```
src/FigLab/                 namespace package: no __init__.py, so other FigLab.* packages coexist
  GPIO/__init__.py          public API: RPi.GPIO functions and constants + FigLab extras
  GPIO/_controller.py       state: mode, set-up channels, board, backend (one per process)
  GPIO/_constants.py        RPi.GPIO constant values
  GPIO/exceptions.py
  GPIO/detect.py            device tree -> board
  GPIO/boards/
    header.py               the 40-pin layout: physical pin <-> BCM, power pins
    raspberry_pi.py         Pi boards: chip label per SoC, line = BCM
    orange_pi.py            Orange Pi boards: physical pin -> Allwinner pin name -> chip/line
  GPIO/backends/
    base.py                 Backend / LineHandle interface (chip label + offset; no BCM)
    gpiod_v2.py, gpiod_v1.py
    simulation.py
  GPIO/__main__.py          `python -m FigLab.GPIO info|pins|check|boards`
```

A call goes through these layers:

1. **API** (`__init__`, `_controller`): checks arguments as RPi.GPIO does and keeps
   per-channel state, keyed by *physical* pin so BCM and BOARD can't disagree.
2. **Translation** (`boards`): the channel becomes a `HeaderPin` with a chip label
   and line offset.
3. **Backend**: requests and drives the line.

Backends know nothing about numbering. Boards know nothing about libgpiod.

## Board detection

`/proc/device-tree/compatible` (falling back to `/sys/firmware/devicetree/base`) is
read, and the board whose **board-specific** compatible string (such as
`xunlong,orangepi-zero2w`) appears in it is chosen. A SoC string alone (such as
`allwinner,sun50i-h618`) never matches, because boards with the same SoC wire their
headers differently. No match raises `UnsupportedBoardError` with the model and
compatible strings seen, the supported boards, and the overrides
(`FIGLAB_GPIO_BOARD`, `configure(board=...)`).

Detection happens on first use, not at import, and only reads files.

## Pin-map strategy

1. **One header table** (`boards/header.py`) defines BCM ↔ physical pin, as on the
   Raspberry Pi. Board modules only say what drives each physical pin, so a BCM
   number can't mean a different position on another board.
2. **Chips are found by label**, never by `/dev/gpiochipN` number, which changes
   between kernels (the Pi 5's RP1 chip was `gpiochip4` on older kernels and
   `gpiochip0` on newer ones).
3. **Every map cites its sources**, and tests check it against them:
   - Raspberry Pi: board `.dts` files (compatible strings, `gpio-line-names`) and the
     pinctrl drivers (chip labels `pinctrl-bcm2835`, `pinctrl-bcm2711`, `pinctrl-rp1`)
     in raspberrypi/linux rpi-6.12.y. On every Pi, line offset = BCM number.
   - Orange Pi Zero 2W: WiringOP `physToGpio_ZERO_2_W`. Chip `300b000.pinctrl`
     (288 lines) was confirmed on a booted board, and the commonly used pins were checked
     as inputs with pulls.
   - Orange Pi 4 Pro: WiringOP `physToGpio_4_PRO`; the vendor kernel
     (orangepi-xunlong/linux-orangepi `orange-pi-6.6-sun60iw2`,
     `bsp/drivers/pinctrl/pinctrl-sunxi.c`) labels chips with `dev_name()` and numbers
     lines `pin - pin_base`. The board's DTB puts the main controller at
     `2000000.pinctrl` (banks A–K) and the R controller at `7025000.pinctrl`
     (banks L and up). So `PL9` is line 9 on `7025000.pinctrl`, not line 361. The
     default DTB gives no header pin to another device (`PD0` appears in a
     `husb311-int` pin group that nothing uses).
4. **Checks at run time.** Where the kernel names lines `GPIOn` (Raspberry Pi), a
   name that contradicts the map raises `BoardMismatchError` instead of driving a
   possibly wrong pin. `python -m FigLab.GPIO check` lists every header line's
   kernel state without changing anything.
5. **Each board records its status** (`Verification`): sources only, partly
   checked on hardware, or tested on hardware. `board_info()` and the docs show it.

## Resource handling

- Each set-up channel is one libgpiod line request (one file descriptor), held
  until `cleanup()`.
- `setup()` checks the kernel's line info first. A line held elsewhere raises
  `ChannelInUseError` with the holder's name. A line left driven as an output gives
  RPi.GPIO's "already in use" warning.
- Outputs are requested with their initial level in the same request, so they
  never glitch to the other level.
- `cleanup()` makes each line an input without a pull, then releases it. Every
  line is released even if one reconfiguration fails, and the first error is
  raised afterwards. A full `cleanup()` also resets the numbering mode and closes
  the chips.
- If a program exits without `cleanup()`, the kernel releases its lines and the
  pins keep their last state, as with RPi.GPIO.
- All public functions take a process-wide lock, so threads may share the module.

## Differences from RPi.GPIO

| RPi.GPIO | FigLab.GPIO | Why |
|---|---|---|
| A second process can set up a pin already in use (with a warning) | `ChannelInUseError` naming the holder | The character device gives each line to one requester. This also prevents two programs fighting over a pin. |
| `setup(OUT)` without `initial` keeps the previous level | starts `LOW` | A line request must state an output level, and LOW is the safe choice |
| `gpio_function()` reports `I2C`, `SPI`, `SERIAL`, `HARD_PWM` | `IN`, `OUT`, or `UNKNOWN` for lines held by a driver | Pin-mux state isn't visible through the GPIO interface on every SoC |
| Reads registers directly, so is very fast | one system call per read/write (tens of microseconds) | Fine for buttons, LEDs and sensors. Bit-banged protocols with tight timing need a kernel driver on any board. |
| `RPI_INFO` has RAM, revision, etc. | `TYPE`, `MANUFACTURER`, `PROCESSOR`; others `"unknown"` | Board-independent |
| Software `PWM` timed in C | software `PWM` timed by a small helper process (libgpiod 2.x), or a Python thread elsewhere | Same API and duty-cycle range. The helper keeps the program's own work from delaying pulses; other busy programs can still stretch one now and then, as with RPi.GPIO |
| Event callbacks on a C thread, edges from `/sys/class/gpio` | callbacks on one Python thread, edges from the kernel's line events; `bouncetime` in software, as RPi.GPIO does | Edge timestamps come from the kernel, so the bounce time is measured accurately |
| Changing a watched input's pull keeps watching | same, but FigLab.GPIO briefly turns edge detection off and on, and an edge in that moment is missed | Allwinner pins stop raising interrupts after a reconfigure unless re-armed |
| `add_event_detect()` returns at once | it takes about 2 ms, and a rising edge in those 2 ms is ignored | Allwinner reports a false rising edge when detection starts on a HIGH pin |

Board-to-board differences that no library can hide:

- Peripherals on the same header positions: I2C/SPI/UART bus numbers and PWM
  channels differ (see [pin-tables.md](pin-tables.md)). Code that opens
  `/dev/i2c-1` needs the bus number for the board.
- Default pulls at power-on and pull resistor strength differ between SoCs, so set
  `pull_up_down` explicitly.
- On the Orange Pi Zero 2W, pins 8/10 (BCM 14/15) are the serial console by default.
- CPU speed affects software timing (software PWM, ultrasonic sensors).

## Edge detection and PWM

- Edge detection: each watched input's line is requested with edge events, and
  one background thread waits on all their file descriptors (`_events.py`).
  It filters edges by the bounce time using the kernel's timestamps, sets the
  `event_detected()` flag, and runs the callbacks one after another without
  holding any FigLab.GPIO lock, so callbacks may call any GPIO function,
  including `remove_event_detect()` and `cleanup()`. `wait_for_edge()` waits in
  the calling thread and doesn't hold the lock either.
- PWM: with libgpiod 2.x, each running `GPIO.PWM` is timed by a helper process
  (`_pwm_worker.py`, standard library only) that sets the line through the line
  request's file descriptor, passed to it at start. A thread in the program can't
  do this job: while the program runs Python code, the global interpreter lock
  holds the thread up for up to 5 ms. Measured on the Orange Pi 4 Pro, 1.5 ms
  servo pulses came out 5-50 ms during a busy loop with a thread, and within
  1.40-1.56 ms with the helper. Commands go over a pipe; when the pipe closes
  (`stop()`, or the program dies) the helper finishes the pulse going out, sets
  the pin LOW and exits. It runs in its own session, so Ctrl+C reaches only the
  program, which then stops it. With libgpiod 1.x, in the simulator, or if the
  helper can't start, a thread does the same job (`FIGLAB_GPIO_PWM=thread`
  forces it). As in RPi.GPIO, a PWM object stops when nothing references it any
  more, and `cleanup()` stops it before releasing the line. `stop()` never cuts
  a pulse short: a servo keeps the last pulse it got.
  The helper sleeps normally until 2 ms before an edge, then takes 0.1 ms naps
  and spins the last 0.1 ms. One long sleep woke a median 0.2 ms and up to
  0.7 ms late on an idle Orange Pi 4 Pro, because the CPU had gone into a deep
  idle state; a CPU that only naps that briefly stays in its shallowest idle
  state and wakes in microseconds. This costs about 2 % of one CPU at 50 Hz.
- The simulator queues edge events when an input's level changes, and
  `simulator().connect(out, in)` wires an output to an input, so programs using
  both can be tested without a board.

## Planned

- Full hardware runs on Pi 3/4/5 and the Orange Pi Zero 2W.
- Hardware PWM where the board exposes it (on the Orange Pi 4 Pro the kernel offers
  it on pins 12, 32, 33 and 35, as on a Pi, but needs a device-tree overlay), a
  gpiozero pin factory,
  optional I2C/SPI helpers that know each board's bus numbers, and more boards.
