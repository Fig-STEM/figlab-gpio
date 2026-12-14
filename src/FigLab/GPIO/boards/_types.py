"""Data types that describe a board's 40-pin header."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Iterator, Optional, Tuple


class PinKind(str, Enum):
    GPIO = "gpio"
    POWER_3V3 = "3.3V"
    POWER_5V = "5V"
    GROUND = "GND"


class Verification(str, Enum):
    """How much of a board definition has been checked, and how."""

    #: Pin map checked against sources (kernel device tree / driver, vendor tables)
    #: but this library has not been run on the board.
    SOURCES = "verified against sources, not yet tested on hardware"
    #: Pin map checked on hardware (lines exist, inputs and pulls behave), but
    #: this library has not completed the hardware test plan on the board.
    HARDWARE_PARTIAL = "pin map partly checked on hardware"
    #: The full hardware test plan (docs/hardware-testing.md) passed.
    HARDWARE = "tested on hardware"


@dataclass(frozen=True)
class HeaderPin:
    """One position on the 40-pin header.

    ``chip`` and ``line`` say which Linux GPIO character device line drives the
    pin: ``chip`` is the gpiochip *label* (stable across boots, unlike the
    ``/dev/gpiochipN`` number) and ``line`` is the offset within that chip.
    """

    physical: int
    kind: PinKind
    bcm: Optional[int] = None
    chip: Optional[str] = None
    line: Optional[int] = None
    #: The SoC's own name for the pin, e.g. ``GPIO17`` or ``PH2``.
    soc_name: Optional[str] = None
    #: Alternate functions documented for this pin (informational).
    functions: Tuple[str, ...] = ()
    #: If the kernel names this line, the name it should have. Used as a
    #: sanity check that the right chip was found.
    line_name: Optional[str] = None
    notes: Optional[str] = None
    #: Something on the board (a pull-up resistor or level shifter) holds the pin
    #: HIGH more strongly than the SoC's internal pull-down, so PUD_DOWN can't
    #: make it read LOW. Buttons on it must switch to GND and use PUD_UP.
    held_high: bool = False

    @property
    def is_gpio(self) -> bool:
        return self.kind is PinKind.GPIO


@dataclass(frozen=True)
class Board:
    id: str
    name: str
    manufacturer: str
    soc: str
    #: Device-tree ``compatible`` strings that identify this board. The first
    #: one is the board-specific string.
    compatibles: Tuple[str, ...]
    pins: Tuple[HeaderPin, ...]
    verification: Verification
    #: Where the pin map comes from.
    sources: Tuple[str, ...] = ()
    notes: Tuple[str, ...] = ()
    _by_physical: Dict[int, HeaderPin] = field(default_factory=dict, repr=False, compare=False)
    _by_bcm: Dict[int, HeaderPin] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        for pin in self.pins:
            if pin.physical in self._by_physical:
                raise ValueError(f"{self.id}: physical pin {pin.physical} defined twice")
            self._by_physical[pin.physical] = pin
            if pin.bcm is not None:
                if pin.bcm in self._by_bcm:
                    raise ValueError(f"{self.id}: BCM {pin.bcm} defined twice")
                self._by_bcm[pin.bcm] = pin

    def by_physical(self, number: int) -> Optional[HeaderPin]:
        return self._by_physical.get(number)

    def by_bcm(self, number: int) -> Optional[HeaderPin]:
        return self._by_bcm.get(number)

    def gpio_pins(self) -> Iterator[HeaderPin]:
        return (p for p in self.pins if p.is_gpio)

    @property
    def chips(self) -> Tuple[str, ...]:
        seen: Dict[str, None] = {}
        for p in self.gpio_pins():
            assert p.chip is not None
            seen.setdefault(p.chip, None)
        return tuple(seen)
