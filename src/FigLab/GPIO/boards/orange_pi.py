"""Orange Pi boards (Allwinner SoCs).

Allwinner names pins by bank letter and number (``PH2``). The Linux sunxi
pinctrl driver numbers a controller's lines from its first bank:
``line = (bank - first_bank) * 32 + pin``. The main controller starts at bank
A; the "R" (always-on) controller on newer SoCs starts at bank L.

Header positions come from Orange Pi's WiringOP (``physToGpio_*`` tables in
``wiringPi/wiringPi.c``, which use global numbers ``bank * 32 + pin``). The
tests cross-check every line here against those raw tables.
"""

from __future__ import annotations

from typing import Dict, FrozenSet, Optional, Tuple

from ._types import Board, HeaderPin, PinKind, Verification
from .header import HEADER_SIZE, PHYSICAL_TO_BCM, POWER_PINS

PINS_PER_BANK = 32


def sunxi_global_number(soc_name: str) -> int:
    """``PH2`` -> 7 * 32 + 2 = 226 (the number WiringOP and sysfs use)."""
    if len(soc_name) < 3 or soc_name[0] != "P" or not soc_name[1].isalpha():
        raise ValueError(f"not an Allwinner pin name: {soc_name!r}")
    bank = ord(soc_name[1].upper()) - ord("A")
    return bank * PINS_PER_BANK + int(soc_name[2:])


def _pins(
    table: Dict[int, Tuple[str, Tuple[str, ...], Optional[str]]],
    chips: Tuple[Tuple[str, str], ...],
    held_high: FrozenSet[int] = frozenset(),
) -> Tuple[HeaderPin, ...]:
    """Build the header from ``physical -> (soc_name, functions, notes)``.

    ``chips`` is ``((first_bank, label), ...)`` sorted by first bank; a pin
    belongs to the last controller whose first bank is <= the pin's bank.
    ``held_high`` lists the physical pins the board holds HIGH (measured).
    """
    pins = []
    for physical in range(1, HEADER_SIZE + 1):
        if physical in POWER_PINS:
            pins.append(HeaderPin(physical=physical, kind=POWER_PINS[physical]))
            continue
        soc_name, functions, notes = table[physical]
        bank = soc_name[1]
        first_bank, label = [c for c in chips if c[0] <= bank][-1]
        base = (ord(first_bank) - ord("A")) * PINS_PER_BANK
        pins.append(
            HeaderPin(
                physical=physical,
                kind=PinKind.GPIO,
                bcm=PHYSICAL_TO_BCM[physical],
                chip=label,
                line=sunxi_global_number(soc_name) - base,
                soc_name=soc_name,
                functions=functions,
                notes=_HELD_HIGH if physical in held_high and notes is None else notes,
                held_high=physical in held_high,
            )
        )
    return tuple(pins)


_HELD_HIGH = "held HIGH by the board: reads HIGH even with PUD_DOWN (measured)"

_PE_WEAK = ("held HIGH by the board: reads HIGH even with PUD_DOWN; can pull LOW but "
            "barely drives HIGH, so wire an LED from 3.3V to the pin and turn it on "
            "with LOW (measured)")

_CONSOLE = "UART0 serial console on most images; free it before using as GPIO"

# Orange Pi Zero 2W (Allwinner H618). One controller for all header pins:
# 300b000.pinctrl (288 lines). The R controller (7022000.pinctrl) has no
# header pins. Functions are WiringOP's `gpio readall` labels.
_ZERO_2W: Dict[int, Tuple[str, Tuple[str, ...], Optional[str]]] = {
    3: ("PI8", ("I2C1 SDA",), None),
    5: ("PI7", ("I2C1 SCL",), None),
    7: ("PI13", ("PWM3",), None),
    8: ("PH0", ("UART0 TX",), _CONSOLE),
    10: ("PH1", ("UART0 RX",), _CONSOLE),
    11: ("PH2", ("UART5 TX",), None),
    12: ("PI1", (), None),
    13: ("PH3", ("UART5 RX",), None),
    15: ("PI5", ("UART2 TX",), None),
    16: ("PI14", ("PWM4",), None),
    18: ("PH4", (), None),
    19: ("PH7", ("SPI1 MOSI",), None),
    21: ("PH8", ("SPI1 MISO",), None),
    22: ("PI6", ("UART2 RX",), None),
    23: ("PH6", ("SPI1 CLK",), None),
    24: ("PH5", ("SPI1 CS0",), None),
    26: ("PH9", ("SPI1 CS1",), None),
    27: ("PI10", ("I2C2 SDA",), None),
    28: ("PI9", ("I2C2 SCL",), None),
    29: ("PI0", (), None),
    31: ("PI15", (), None),
    32: ("PI11", ("PWM1",), None),
    33: ("PI12", (), None),
    35: ("PI2", (), None),
    36: ("PC12", (), None),
    37: ("PI16", (), None),
    38: ("PI4", (), None),
    40: ("PI3", (), None),
}

ORANGE_PI_ZERO_2W = Board(
    id="orange-pi-zero-2w",
    name="Orange Pi Zero 2W",
    manufacturer="Xunlong (Orange Pi)",
    soc="Allwinner H618",
    compatibles=("xunlong,orangepi-zero2w", "allwinner,sun50i-h618"),
    pins=_pins(_ZERO_2W, (("A", "300b000.pinctrl"),)),
    verification=Verification.HARDWARE_PARTIAL,
    sources=(
        "orangepi-xunlong/wiringOP: physToGpio_ZERO_2_W, physNames_ZERO_2_W",
        "Armbian (mainline 6.18) on a Zero 2W: gpiochip labels and line counts",
    ),
    notes=(
        "Checked on hardware with libgpiod as inputs: BCM 5, 6, 9, 10, 11, 13, 17, 18, "
        "22, 23, 24, 25, 27 are free, read high with pull-up and low with pull-down.",
        "Header pins 8 and 10 (BCM 14/15) are the serial console by default.",
    ),
)

# Orange Pi 4 Pro (Allwinner A733, Orange Pi vendor kernel 6.6 "sun60iw2").
# Two controllers reach the header:
#   2000000.pinctrl  "allwinner,sun60iw2-pinctrl"    banks A-K, line = bank*32+pin
#   7025000.pinctrl  "allwinner,sun60iw2-r-pinctrl"  banks L-, line = (bank-L)*32+pin
# Labels are dev_name() and lines are pin - pin_base in the vendor driver
# (bsp/drivers/pinctrl/pinctrl-sunxi.c, branch orange-pi-6.6-sun60iw2).
_FOUR_PRO: Dict[int, Tuple[str, Tuple[str, ...], Optional[str]]] = {
    3: ("PB3", ("I2C0 SDA",), None),
    5: ("PB2", ("I2C0 SCL",), None),
    7: ("PL4", ("S_PWM0 channel 2",), None),
    8: ("PL6", ("UART7 TX",), None),
    10: ("PL7", ("UART7 RX",), None),
    11: ("PL9", (), None),
    12: ("PL8", (), None),
    13: ("PL12", (), None),
    15: ("PK9", (), None),
    16: ("PL5", (), None),
    18: ("PL2", (), None),
    19: ("PE2", ("SPI3 MOSI",), _PE_WEAK),
    21: ("PE3", ("SPI3 MISO",), _PE_WEAK),
    22: ("PD23", (), None),
    23: ("PE1", ("SPI3 CLK",), _PE_WEAK),
    24: ("PE12", ("SPI3 CS0",), _PE_WEAK),
    26: ("PE4", (), _PE_WEAK),
    27: ("PB5", (), None),
    28: ("PB4", (), None),
    29: ("PD0", (), None),
    31: ("PD1", (), None),
    32: ("PD5", (), None),
    33: ("PD2", (), None),
    35: ("PD3", (), None),
    36: ("PD6", (), None),
    37: ("PD4", (), None),
    38: ("PD7", (), None),
    40: ("PL13", (), None),
}

# Measured on a 4 Pro (vendor kernel 6.6.98): with nothing connected these read
# HIGH with pull-up, pull-off AND pull-down, although debugfs pinconf shows the
# kernel applied the pull-down. Something on the board (pull-up resistors or
# level shifters; no schematic to say which) beats the SoC's ~100 kOhm pull.
# BCM 2, 3, 7, 8, 9, 10, 11, 14, 15, 22.
_FOUR_PRO_HELD_HIGH = frozenset({3, 5, 26, 24, 21, 19, 23, 8, 10, 15})

ORANGE_PI_4_PRO = Board(
    id="orange-pi-4-pro",
    name="Orange Pi 4 Pro",
    manufacturer="Xunlong (Orange Pi)",
    soc="Allwinner A733",
    compatibles=("xunlong,orangepi-4-pro", "arm,sun60iw2p1"),
    pins=_pins(
        _FOUR_PRO,
        (("A", "2000000.pinctrl"), ("L", "7025000.pinctrl")),
        held_high=_FOUR_PRO_HELD_HIGH,
    ),
    verification=Verification.HARDWARE_PARTIAL,
    sources=(
        "orangepi-xunlong/wiringOP: physToGpio_4_PRO, physNames_4_PRO",
        "orangepi-xunlong/linux-orangepi orange-pi-6.6-sun60iw2: "
        "bsp/drivers/pinctrl/pinctrl-sunxi.c, pinctrl-sun60iw2{,-r}.c",
        "sun60i-a733-orangepi-4-pro.dtb from an Armbian vendor-kernel build "
        "(compatible, controller addresses)",
    ),
    notes=(
        "Vendor kernel only: a mainline kernel may name the controllers differently.",
        "Run on a 4 Pro (Armbian, vendor 6.6.98): all 28 lines found and free, pulls "
        "work, outputs pass loopback on BCM 17/27 and 22/23, permissions as on Pi OS, and "
        "the input and output walks pass on all 28 pins (docs/hardware-testing.md).",
        "BCM 2, 3, 7, 8, 9, 10, 11, 14, 15 and 22 are held HIGH by the board: "
        "PUD_DOWN can't pull them LOW, so wire buttons on them to GND with PUD_UP.",
        "BCM 7, 8, 9, 10 and 11 (bank PE) sit behind a level shifter: they pull LOW "
        "strongly but drive HIGH only through its weak pull-ups, so an LED from the pin "
        "to GND stays dark. Wire LEDs from 3.3V (through the resistor) to the pin and "
        "turn them on with LOW, or prefer other pins for LEDs.",
    ),
)

BOARDS = (ORANGE_PI_ZERO_2W, ORANGE_PI_4_PRO)
