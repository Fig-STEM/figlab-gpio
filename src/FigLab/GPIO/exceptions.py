"""Exceptions raised by FigLab.GPIO.

They subclass the built-in types RPi.GPIO raises for the same situations
(``RuntimeError`` for state problems, ``ValueError`` for bad arguments), so
code written for RPi.GPIO catches them unchanged.
"""

from __future__ import annotations

from typing import Optional, Sequence


class GPIOError(RuntimeError):
    """Base class for FigLab.GPIO runtime errors."""


class InvalidChannelError(ValueError):
    """The channel number isn't a GPIO pin in the current numbering mode."""


class UnsupportedBoardError(GPIOError):
    """This computer isn't a board FigLab.GPIO has a verified pin map for."""

    def __init__(
        self,
        model: Optional[str],
        compatibles: Sequence[str],
        supported: Sequence[str],
    ) -> None:
        self.model = model
        self.compatibles = tuple(compatibles)
        self.supported = tuple(supported)
        if model is None and not compatibles:
            seen = "no device tree was found (this doesn't look like a single-board computer)"
        else:
            seen = f"this board reports model {model!r}, compatible {list(compatibles)}"
        super().__init__(
            f"FigLab.GPIO doesn't support this board: {seen}. "
            f"Supported boards: {', '.join(supported)}. "
            "To force a board, set FIGLAB_GPIO_BOARD=<board id> (only if you are sure it "
            "has the same pin wiring). To run without hardware, set "
            "FIGLAB_GPIO_BACKEND=simulation."
        )


class BackendUnavailableError(GPIOError):
    """The hardware backend can't run (missing library, missing GPIO chip)."""


class ChannelInUseError(GPIOError):
    """Another program or kernel driver holds the line."""

    def __init__(self, description: str, consumer: Optional[str]) -> None:
        self.consumer = consumer
        who = f'"{consumer}"' if consumer else "another program or kernel driver"
        super().__init__(
            f"{description} is in use by {who}. Stop the other program, or call "
            "GPIO.cleanup() in the program that set it up. If a kernel driver (I2C, SPI, "
            "UART, 1-Wire...) has the pin, disable that interface or use another pin."
        )


class GPIOPermissionError(GPIOError, PermissionError):
    """The user may not open the GPIO character device."""

    def __init__(self, path: str) -> None:
        self.path = path
        super().__init__(
            f"No permission to open {path}. Add your user to the 'gpio' group "
            "(sudo usermod -aG gpio $USER, then log out and back in) and check that a "
            "udev rule gives that group access to /dev/gpiochip*. Running as root also "
            "works but isn't recommended."
        )


class BoardMismatchError(GPIOError):
    """The kernel's line names contradict the board's pin map."""


class FeatureNotAvailableError(GPIOError, NotImplementedError):
    """A feature that is planned but not implemented yet."""

    def __init__(self, feature: str) -> None:
        super().__init__(
            f"{feature} is not implemented in FigLab.GPIO yet (planned for the next "
            "release). Phase 1 supports setup(), input(), output(), pull-up/down and "
            "cleanup()."
        )
