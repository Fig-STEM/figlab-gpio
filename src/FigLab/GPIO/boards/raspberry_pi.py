"""Raspberry Pi boards.

On every Raspberry Pi the header's GPIO lines are offsets 0-27 of one GPIO
chip, and the offset *is* the BCM number. Only the chip differs:

======================  =====================  ==========================
SoC                     gpiochip label         Kernel source
======================  =====================  ==========================
BCM2837 (Pi 3, Zero 2)  ``pinctrl-bcm2835``    drivers/pinctrl/bcm/pinctrl-bcm2835.c
BCM2711 (Pi 4, 400)     ``pinctrl-bcm2711``    drivers/pinctrl/bcm/pinctrl-bcm2835.c
BCM2712 (Pi 5)          ``pinctrl-rp1``        drivers/pinctrl/pinctrl-rp1.c (RP1 I/O chip)
======================  =====================  ==========================

The chip is found by label, not by ``/dev/gpiochipN``: on a Pi 5 the RP1 chip
was ``gpiochip4`` on older kernels and ``gpiochip0`` on newer ones.

Board ``compatible`` strings are from the board device trees in
raspberrypi/linux (``arch/arm/boot/dts/broadcom/bcm27*-rpi-*.dts``, rpi-6.12.y).
"""

from __future__ import annotations

from typing import Tuple

from ._types import Board, HeaderPin, PinKind, Verification
from .header import HEADER_SIZE, PHYSICAL_TO_BCM, POWER_PINS, RASPBERRY_PI_FUNCTIONS

_SOURCES = (
    "raspberrypi/linux rpi-6.12.y: board .dts files (compatible, gpio-line-names)",
    "raspberrypi/linux rpi-6.12.y: pinctrl-bcm2835.c and pinctrl-rp1.c (chip labels)",
)


_I2C_PULL_UP = "1.8 kOhm pull-up to 3.3V on the board: reads HIGH even with PUD_DOWN"


def _line_name(bcm: int) -> str:
    # The Pi device trees name header lines GPIO2..GPIO27; lines 0 and 1 are
    # ID_SDA/ID_SCL (Pi 3/4) or ID_SD/ID_SC (Pi 5), so they are not checked.
    return f"GPIO{bcm}"


def _pins(chip: str) -> Tuple[HeaderPin, ...]:
    pins = []
    for physical in range(1, HEADER_SIZE + 1):
        if physical in POWER_PINS:
            pins.append(HeaderPin(physical=physical, kind=POWER_PINS[physical]))
            continue
        bcm = PHYSICAL_TO_BCM[physical]
        pins.append(
            HeaderPin(
                physical=physical,
                kind=PinKind.GPIO,
                bcm=bcm,
                chip=chip,
                line=bcm,
                soc_name=f"GPIO{bcm}",
                functions=RASPBERRY_PI_FUNCTIONS.get(bcm, ()),
                line_name=_line_name(bcm) if bcm >= 2 else None,
                notes=_I2C_PULL_UP if bcm in (2, 3) else None,
                held_high=bcm in (2, 3),
            )
        )
    return tuple(pins)


_BCM2837 = "pinctrl-bcm2835"
_BCM2711 = "pinctrl-bcm2711"
_RP1 = "pinctrl-rp1"

RASPBERRY_PI_3_B = Board(
    id="raspberry-pi-3-b",
    name="Raspberry Pi 3 Model B",
    manufacturer="Raspberry Pi",
    soc="BCM2837",
    compatibles=("raspberrypi,3-model-b", "brcm,bcm2837"),
    pins=_pins(_BCM2837),
    verification=Verification.SOURCES,
    sources=_SOURCES,
)

RASPBERRY_PI_3_B_PLUS = Board(
    id="raspberry-pi-3-b-plus",
    name="Raspberry Pi 3 Model B+",
    manufacturer="Raspberry Pi",
    soc="BCM2837",
    compatibles=("raspberrypi,3-model-b-plus", "brcm,bcm2837"),
    pins=_pins(_BCM2837),
    verification=Verification.SOURCES,
    sources=_SOURCES,
)

RASPBERRY_PI_3_A_PLUS = Board(
    id="raspberry-pi-3-a-plus",
    name="Raspberry Pi 3 Model A+",
    manufacturer="Raspberry Pi",
    soc="BCM2837",
    compatibles=("raspberrypi,3-model-a-plus", "brcm,bcm2837"),
    pins=_pins(_BCM2837),
    verification=Verification.SOURCES,
    sources=_SOURCES,
)

RASPBERRY_PI_ZERO_2_W = Board(
    id="raspberry-pi-zero-2-w",
    name="Raspberry Pi Zero 2 W",
    manufacturer="Raspberry Pi",
    soc="BCM2837 (RP3A0)",
    compatibles=("raspberrypi,model-zero-2-w", "brcm,bcm2837"),
    pins=_pins(_BCM2837),
    verification=Verification.SOURCES,
    sources=_SOURCES,
)

RASPBERRY_PI_4_B = Board(
    id="raspberry-pi-4-b",
    name="Raspberry Pi 4 Model B",
    manufacturer="Raspberry Pi",
    soc="BCM2711",
    compatibles=("raspberrypi,4-model-b", "brcm,bcm2711"),
    pins=_pins(_BCM2711),
    verification=Verification.SOURCES,
    sources=_SOURCES,
)

RASPBERRY_PI_400 = Board(
    id="raspberry-pi-400",
    name="Raspberry Pi 400",
    manufacturer="Raspberry Pi",
    soc="BCM2711",
    compatibles=("raspberrypi,400", "brcm,bcm2711"),
    pins=_pins(_BCM2711),
    verification=Verification.SOURCES,
    sources=_SOURCES,
)

RASPBERRY_PI_5 = Board(
    id="raspberry-pi-5",
    name="Raspberry Pi 5",
    manufacturer="Raspberry Pi",
    soc="BCM2712 + RP1",
    compatibles=("raspberrypi,5-model-b", "brcm,bcm2712"),
    pins=_pins(_RP1),
    verification=Verification.HARDWARE_PARTIAL,
    sources=_SOURCES,
)

# The Pi 500's device tree includes the Pi 5's (bcm2712-rpi-500.dts), so its header
# is the same RP1 pins.
RASPBERRY_PI_500 = Board(
    id="raspberry-pi-500",
    name="Raspberry Pi 500",
    manufacturer="Raspberry Pi",
    soc="BCM2712 + RP1",
    compatibles=("raspberrypi,500", "brcm,bcm2712"),
    pins=_pins(_RP1),
    verification=Verification.SOURCES,
    sources=_SOURCES,
)

BOARDS = (
    RASPBERRY_PI_3_B,
    RASPBERRY_PI_3_B_PLUS,
    RASPBERRY_PI_3_A_PLUS,
    RASPBERRY_PI_ZERO_2_W,
    RASPBERRY_PI_4_B,
    RASPBERRY_PI_400,
    RASPBERRY_PI_5,
    RASPBERRY_PI_500,
)
