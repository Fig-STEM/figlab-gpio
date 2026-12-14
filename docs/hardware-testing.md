# Hardware testing

The unit tests (`pytest`) run on a simulated board and on fake libgpiod bindings.
They show that the library's logic is right. They **don't** show that a pin
works on a board. Only the procedure below does, and a board's status in
[the README](../README.md#status) changes only when it passes.

## Current results

| Board | Kernel / OS | Result |
|---|---|---|
| Orange Pi Zero 2W | Armbian, mainline 6.18, gpiod 2.2 | **Pin map only, checked before this library existed:** chips `300b000.pinctrl` (288 lines) and `7022000.pinctrl` (32 lines) present. With libgpiod, lines for BCM 5, 6, 9, 10, 11, 13, 17, 18, 22, 23, 24, 25 and 27 were free, read 1 with pull-up and 0 with pull-down, and accepted edge detection. FigLab.GPIO itself has **not** been run on it yet. |
| Raspberry Pi 5 | Raspberry Pi OS trixie, kernel 6.18.60+rpt-rpi-2712, gpiod 2.2.1 | **Partly tested** 2026-12-13. Detects `raspberry-pi-5` with backend `gpiod-v2`, chip `pinctrl-rp1`. `check` exits 0 with all 28 lines free. `test_hardware.py` without a jumper: 36 passed, 11 loopback tests skipped (every header line exists; pulls and edge detection on BCM 5, 6, 10, 13, 17, 18, 22–25, 27; a second process gets a clear error). With a direct jumper between pins 11 and 12 (`FIGLAB_GPIO_LOOPBACK=17:18,18:17`, servo still on pin 12): 58 passed, 3 runs out of 3. Through the wire: callback latency median 0.03–0.04 ms, max 0.14 ms; PWM 50 Hz 7.5 % pulses 1.488–1.501 ms, periods 19.988–20.012 ms; 50 Hz 25 % and 100 Hz 50 % medians exact, every pulse within 0.02 ms; 500 Hz 75 % period median exact, pulse median 1.554 ms for 1.5; while the program is busy, 50 of 50 pulses 1.490–1.502 ms. Permissions: as `nobody`, `setup()` raises `GPIOPermissionError` (a `PermissionError`) with the group hint and `check` exits 1. Walks (2026-12-13): `walk inputs` 28/28 OK with edge detection on every pin; on 5 pins (16, 29, 31, 32, 33) the first touch read a neighbouring pin (one pin each time, never two), and the second read the right one. `walk outputs` 28/28 blink at full brightness (no dim pins, unlike the Orange Pi 4 Pro). Not done: examples with a button and PIR (step 4); step 6 doesn't apply (trixie, gpiod 2.x). Servo script (0°, 90°, 180°, 90°, 50 Hz) on pin 12 (BCM 18), pulses read from RP1's input register through `/dev/gpiomem0` at 1.4 µs resolution: 5 runs, ~100 pulses each, medians within 2 µs of 500/1500/2500 µs, every pulse within 11 µs of its target (except the first of each recording, which the recorder catches late), periods within 0.2 ms except 2 of 485. |
| Orange Pi 4 Pro | Armbian 26.11 trixie, vendor 6.6.98-vendor-sun60iw2, gpiod 2.2.0 | **Steps 1–3 and 5 pass, including both walks; step 4 partly done** (6 is Pi-only). 2026-12-07. `info` detects `orange-pi-4-pro` with backend `gpiod-v2`; `check` exits 0 with all 28 lines present and free (`2000000.pinctrl` 352 lines, `7025000.pinctrl` 64 lines). `test_hardware.py` over BCM 0–27: 59 passed, loopback skipped. BCM 2, 3, 7, 8, 9, 10, 11, 14, 15 and 22 read HIGH with pull-down (see below); they are marked `held_high`. Loopback with a direct jumper between pins 11 and 13 (`FIGLAB_GPIO_LOOPBACK=17:27,27:17`): passes in both directions, 20 runs out of 20, and the full suite with it gives 61 passed. After an output is released, the other pin's pull-up takes about 25 µs to read HIGH, so the test waits up to 10 ms. Pins 15 ↔ 16 (`22:23,23:22`, direct jumper): pass in both directions, 10 runs out of 10, so held-high BCM 22 drives LOW and HIGH and BCM 23 can pull it LOW. Permissions: `/dev/gpiochip*` is `root:gpio` 0660 by udev rule, as on Raspberry Pi OS, and the image's user is in `gpio`; as `nobody`, `setup()` raises `GPIOPermissionError` (a `PermissionError`) with the group hint and `check` exits 1. Real parts: an LED with a resistor on pin 11 blinks from a script (`import FigLab.GPIO as GPIO`, BCM 17). Walks (2026-12-11): `walk inputs` 28/28 OK, each pin first touch; `walk outputs` 28/28 blink, but pins 19, 21, 23, 24, 26 (BCM 10, 9, 11, 8, 7: bank PE) light the LED dimly. Example scripts with a button and PIR not run yet. Edge detection and PWM (2026-12-12, jumper 11 ↔ 13): every pin accepts edge detection; with the wire, all event tests and PWM measurements pass in 5 full runs of 106 tests (see below). `walk inputs` with edge checks: 27/28 pins read LOW and reported the edge on the first touch; pin 21 (BCM 9) read LOW but reported no edge once. A 10-minute monitor of pin 21 afterwards reported every press and release as edges (6 presses, 18 falling edges with contact bounce, the same as pin 19), so edge detection works on all 28 pins and that miss is unexplained. |
| Raspberry Pi 3 / Zero 2 W / 4 / 400 / 5 | — | Not tested. The maps come from kernel sources. |

## Procedure

Use a board running its normal OS image (Raspberry Pi OS, or Armbian
for Orange Pi). Disconnect everything from the header. Log in as a normal user in
the `gpio` group.

1. Install it and print the board details:

   ```bash
   pip install figlab-gpio pytest   # or: pip install -e '.[test]' from a checkout
   ```

   ```bash
   python3 -m FigLab.GPIO info
   ```

   ```bash
   python3 -m FigLab.GPIO check
   ```

   Record the output. `check` must exit 0. Lines held by a driver (I2C, SPI, the
   console UART) should match the image's enabled interfaces.

2. Run the automatic hardware tests, with nothing connected:

   ```bash
   FIGLAB_GPIO_HARDWARE_TESTS=1 FIGLAB_GPIO_EXPECT_BOARD=<board id> python3 -m pytest tests/test_hardware.py -v
   ```

   They cover: detection, every header line queryable, pull-up/pull-down readings
   on the commonly used pins in BCM and BOARD numbering, cleanup releasing lines, and a
   second process getting `ChannelInUseError`.

3. Loopback test. Connect BCM 17 → 1 kΩ → BCM 27 (header pins 11 and 13), and
   BCM 22 → 1 kΩ → BCM 23 (pins 15 and 16):

   ```bash
   FIGLAB_GPIO_HARDWARE_TESTS=1 FIGLAB_GPIO_LOOPBACK=17:27,27:17,22:23,23:22 python3 -m pytest tests/test_hardware.py -v -k wired_input
   ```

   This shows outputs really drive the pins, in both directions. With the same
   variable set, the edge-detection and PWM tests also run through the wire (drop
   `-k wired_input` to run them all; add `-s` to see the latency and PWM timing).

   Then walk every pin, which also catches two lines swapped in the board table
   (a loopback between them would still pass):

   ```bash
   python3 -m FigLab.GPIO walk inputs --report walk-inputs.json
   ```

   Every pin is an input with pull-up. Wire a jumper to a GND pin, through a
   1 kΩ resistor so that touching a power pin by mistake doesn't short the supply,
   and touch its free end to each pin it names. Only that pin may read LOW.

   ```bash
   python3 -m FigLab.GPIO walk outputs --report walk-outputs.json
   ```

   One pin at a time blinks. Put an LED (short leg to GND, long leg through 330 Ω
   to a loose jumper) on the pin it names and answer y, d (dim) or n. Both exit 0
   only when every pin passed.

4. Run the examples with real parts (LED + 330 Ω on pin 11, button on pin 13 to
   GND, PIR sensor on pin 16). Check by eye that each behaves as its docstring says.

5. Check permissions: as a user **not** in the `gpio` group, `setup()` must raise
   `GPIOPermissionError` with the group hint.

6. On Raspberry Pi OS bookworm, also run steps 1–3 with the OS's
   `python3-libgpiod` 1.6 (in a venv with `--system-site-packages`, without PyPI
   `gpiod`) to cover the 1.x backend. `info` must say `gpiod-v1`.

Record the board, OS image and kernel (`uname -r`), the gpiod version, and the
pass/fail of each step in the table above.

## Pins the board holds high

Some pins read HIGH with nothing connected even with `PUD_DOWN`, because
something on the board (a pull-up resistor, or a level shifter with built-in
pull-ups) is stronger than the SoC's internal pull-down (around 100 kΩ). A
button wired from such a pin to 3.3 V with `PUD_DOWN` always reads pressed;
wired to GND with `PUD_UP` it works. These pins have `held_high=True` in the
board table: `setup(..., pull_up_down=PUD_DOWN)` on one warns, `pin_info()`
reports it, and `test_input_pulls` expects HIGH there. If that test fails on an
unmarked pin, the board table needs updating.

- Raspberry Pi: BCM 2 and 3 (1.8 kΩ I2C pull-ups, documented by Raspberry Pi).
- Orange Pi 4 Pro (measured): BCM 2, 3, 7, 8, 9, 10, 11, 14, 15, 22. The kernel
  does apply the pull-down: `/sys/kernel/debug/pinctrl/*/pinconf-pins` shows
  `input bias pull down` on these pins, and a held-low pin such as BCM 17 (PL9)
  reads 0 while BCM 14 (PL6) on the same bank reads 1. They read 1 with pull-up,
  pull-off and pull-down at every delay from 0 to 500 ms. No schematic has been
  found, but the pins behave as two groups. BCM 2, 3, 14, 15 and 22 light an LED
  fully, as with plain pull-up resistors. The five bank-PE pins (BCM 7–11,
  header pins 19, 21, 23, 24, 26) sit behind a level shifter: an LED from pin 19
  to GND (330 Ω) stays dark with the pin HIGH, while the same LED from 3.3 V to
  pin 19 lights fully with the pin LOW; pin 11 lights it both ways (2026-12-14).
  So they pull LOW strongly but drive HIGH only through the shifter's weak
  pull-ups, as an auto-direction shifter such as the TXS0108E does (10 kΩ
  pull-ups; its edge accelerator is likely why the walk's blinking showed dimly
  while a steady HIGH shows nothing). The kernel sets the same 20 mA drive and
  GPIO mode on bank PE as on the other pins, so software can't change this.
  As inputs they pass the input walk. As outputs into another chip's input (a
  sensor's trigger, a servo signal) they work, since that draws almost no
  current: with a direct jumper between pins 19 and 11
  (`FIGLAB_GPIO_LOOPBACK=10:17,17:10`, 2026-12-14), every wired test passes in
  both directions, 3 runs out of 3 (outputs, every edge reported, bouncetime,
  `wait_for_edge`, PWM), and PWM from BCM 10 measures as from the other pins
  (50 Hz 7.5 %: pulse median 1.456 ms). `test_input_pulls[17]` fails with the
  wire on, as expected: the shifter's pull-up holds BCM 17 HIGH through it. An
  LED or buzzer has to be wired so the pin sinks current, not sources it.

## Edge detection and PWM on the Orange Pi 4 Pro

Measured through a jumper between pins 11 and 13 (BCM 17 ↔ 27), both directions,
with kernel edge timestamps:

| | Result |
|---|---|
| Edges reported | 100 of 100 toggles 2 ms apart; RISING-only gives 10 of 10 |
| `bouncetime=100` | a burst of 10 pulses of 0.2 ms counts once |
| Callback latency | median 0.23-0.31 ms, max 0.65 ms after `output()` |
| PWM 50 Hz, 7.5 % (servo centre, 1.5 ms) | pulse median 1.46 ms, range 1.35-1.53 ms; period 19.6-20.5 ms |
| PWM 50 Hz 25 %, 100 Hz 50 % | period and pulse medians within 0.04 ms of target |
| PWM 500 Hz 75 % | medians right, but some periods irregular: keep software PWM at 200 Hz or less |
| PWM 50 Hz 7.5 % while the program is busy (a loop, or polling `GPIO.input()`) | 50 of 50 pulses 1.40-1.56 ms with the helper process; with a thread they were 5-50 ms (`test_pwm_keeps_time_while_the_program_is_busy`, wire 11 ↔ 12) |
| Servo script (0°, 90°, 180°, 90°) on an otherwise idle board, 3 runs | pulses start a median 3.5 µs late (95th percentile 7 µs, max 0.3 ms); 7-10 of 303 pulses off by more than 0.05 ms. Before the helper napped near edges: 95th percentile 26 µs, max 0.2 ms, 17-27 off by more than 0.05 ms (recorder interrupt on CPU 7, PWM on CPUs 0-5) |
| PWM 50 Hz 7.5 % with 8 other programs using every CPU | median 1.495 ms, but about 7 % of pulses off by more than 0.2 ms (up to 2.8 ms): the OS shares the CPU, as for RPi.GPIO |

Two kernel behaviours found on the way, handled in the backends:

- **Reconfiguring a watched input stops its interrupt.** The kernel sets the pin
  back to "GPIO input" and only re-requests the interrupt when the edge setting
  changes, and on Allwinner the interrupt is a separate pin function. The 2.x
  backend turns edge detection off and on again after a reconfigure
  (`test_edge_detection_survives_a_pull_change`).
- **Turning edge detection on while the pin is HIGH reports a rising edge** that
  never happened, every time, 15-70 µs later; and pulses right after turning it on
  can be missed. The backends wait 2 ms after turning detection on and drop that
  edge, so a button idling HIGH doesn't fire its callback at `add_event_detect()`.

Also seen: the kernel queues 16 edge events per line by default and drops later
ones, so the 2.x backend asks for 256.

## Things only hardware can show

- That each mapped line really is the header pin (loopback, step 3).
- That pull-up/pull-down work and are strong enough for typical circuits (buttons, LEDs, sensors).
- That no default driver holds a commonly used pin on each OS image.
- The Orange Pi 4 Pro's vendor kernel behaving as its source says (labels, R-controller
  offsets, bias support).
- Edge-event latency, debounce, and software PWM jitter on each board: measured on
  the 4 Pro (above); still to do on the Zero 2W's slower CPU and the Pis, and
  ultrasonic sensor timing.
