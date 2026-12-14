# Contributing

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
```

```bash
pip install -e '.[test]'
```

```bash
python -m pytest
```

The tests need no hardware. `tests/test_hardware.py` runs only on a board with
`FIGLAB_GPIO_HARDWARE_TESTS=1` (see [docs/hardware-testing.md](docs/hardware-testing.md)).
Please say in pull requests whether you ran it, and on which board.

Rules:

- Keep the API compatible with RPi.GPIO: the same names, constant values, argument
  checks and exception types.
- Importing `FigLab.GPIO` and calling `setmode()` must not touch any pin.
- Never fall back to simulation on its own; it only runs when asked for.
- Don't copy code from other GPIO libraries without checking their license is
  compatible with MIT and crediting it.

## Adding a board

A wrong pin map can drive the wrong pin, so a board is only added with sources.

1. Find the board's **board-specific** device-tree `compatible` string
   (`tr '\0' '\n' < /proc/device-tree/compatible`, first line).
2. For each GPIO pin on the 40-pin header, find which SoC pin drives it, from the
   vendor's schematic, pinout or GPIO library tables. Copy the raw table into
   `tests/test_boards.py` so the definition is cross-checked against it.
3. Find which gpiochip each pin is on and its **line offset** in that chip, and
   the chip's **label**. Use the kernel source (the pinctrl driver's
   `gpio_chip.label`, and how it numbers lines) and, ideally, `gpiodetect` /
   `gpioinfo` on a booted board. Don't assume offsets are global pin numbers:
   Allwinner "R" controllers start at their own bank.
4. Write the `Board` in `src/FigLab/GPIO/boards/` with `sources`, `notes`, and the
   honest `verification` level, and add it to that module's `BOARDS`.
5. Add its compatible/model to `tests/test_detect.py` and run
   `python scripts/gen_pin_tables.py`.
6. If you have the board, follow the hardware test plan and add the results.

## Releasing

Bump `version` in `pyproject.toml` and `__version__` in
`src/FigLab/GPIO/__init__.py`, update `CHANGELOG.md`, tag, and build with
`python -m build`.
