"""The Raspberry Pi 40-pin header layout, which every supported board follows.

This is the single definition of "BCM number N is at physical pin P". Board
modules only say which chip line sits behind each physical pin, so a BCM
number always means the same header position on every board.
"""

from __future__ import annotations

from typing import Dict, Tuple

from ._types import PinKind

#: Physical pin -> power/ground kind, for the 12 non-GPIO pins.
POWER_PINS: Dict[int, PinKind] = {
    1: PinKind.POWER_3V3,
    2: PinKind.POWER_5V,
    4: PinKind.POWER_5V,
    6: PinKind.GROUND,
    9: PinKind.GROUND,
    14: PinKind.GROUND,
    17: PinKind.POWER_3V3,
    20: PinKind.GROUND,
    25: PinKind.GROUND,
    30: PinKind.GROUND,
    34: PinKind.GROUND,
    39: PinKind.GROUND,
}

#: Physical pin -> BCM GPIO number, for the 28 GPIO pins.
PHYSICAL_TO_BCM: Dict[int, int] = {
    3: 2,
    5: 3,
    7: 4,
    8: 14,
    10: 15,
    11: 17,
    12: 18,
    13: 27,
    15: 22,
    16: 23,
    18: 24,
    19: 10,
    21: 9,
    22: 25,
    23: 11,
    24: 8,
    26: 7,
    27: 0,
    28: 1,
    29: 5,
    31: 6,
    32: 12,
    33: 13,
    35: 19,
    36: 16,
    37: 26,
    38: 20,
    40: 21,
}

BCM_TO_PHYSICAL: Dict[int, int] = {bcm: phys for phys, bcm in PHYSICAL_TO_BCM.items()}

HEADER_SIZE = 40

#: Functions printed on Raspberry Pi pinout diagrams, by BCM number. The same
#: positions carry different peripherals on other boards; see each board module.
RASPBERRY_PI_FUNCTIONS: Dict[int, Tuple[str, ...]] = {
    0: ("ID_SD (HAT EEPROM)",),
    1: ("ID_SC (HAT EEPROM)",),
    2: ("I2C1 SDA",),
    3: ("I2C1 SCL",),
    4: ("GPCLK0",),
    7: ("SPI0 CE1",),
    8: ("SPI0 CE0",),
    9: ("SPI0 MISO",),
    10: ("SPI0 MOSI",),
    11: ("SPI0 SCLK",),
    12: ("PWM0",),
    13: ("PWM1",),
    14: ("UART TXD",),
    15: ("UART RXD",),
    18: ("PWM0", "PCM CLK"),
    19: ("PWM1", "PCM FS"),
}

assert len(POWER_PINS) + len(PHYSICAL_TO_BCM) == HEADER_SIZE
assert set(POWER_PINS).isdisjoint(PHYSICAL_TO_BCM)
assert sorted(PHYSICAL_TO_BCM.values()) == list(range(28))
