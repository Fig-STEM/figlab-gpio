"""FigLab.GPIO: one RPi.GPIO-style API for Raspberry Pi and Orange Pi boards.

    import FigLab.GPIO as GPIO

    GPIO.setmode(GPIO.BCM)           # BCM 17 is header pin 11 on every board
    GPIO.setup(17, GPIO.OUT)
    GPIO.output(17, GPIO.HIGH)
    GPIO.cleanup()

Importing this module only defines functions: it doesn't detect the board,
open GPIO chips or change any pin. Detection happens on first use.

Header pins are 3.3 V logic. Never connect 5 V to a GPIO pin.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from ._constants import (
    BCM,
    BOARD,
    BOTH,
    FALLING,
    HARD_PWM,
    HIGH,
    I2C,
    IN,
    LOW,
    OUT,
    PUD_DOWN,
    PUD_OFF,
    PUD_UP,
    RISING,
    SERIAL,
    SPI,
    UNKNOWN,
)
from ._controller import Channel, Controller
from ._pwm import SoftPWM
from .backends import SimulationBackend
from .exceptions import (
    BackendUnavailableError,
    BoardMismatchError,
    ChannelInUseError,
    FeatureNotAvailableError,
    GPIOError,
    GPIOPermissionError,
    InvalidChannelError,
    UnsupportedBoardError,
)

__version__ = "0.1.0"
VERSION = __version__

_state = Controller()


def _reset(controller: Optional[Controller] = None) -> Controller:
    """Replace all module state (for tests). Doesn't release lines; clean up first."""
    global _state
    _state = controller if controller is not None else Controller()
    return _state


# -- RPi.GPIO API ---------------------------------------------------------------


def setmode(mode: int) -> None:
    """Choose pin numbering: ``GPIO.BCM`` (GPIO numbers) or ``GPIO.BOARD`` (header pins)."""
    _state.setmode(mode)


def getmode() -> Optional[int]:
    """``GPIO.BCM``, ``GPIO.BOARD``, or ``None`` if not set."""
    return _state.mode


def setwarnings(flag: bool) -> None:
    """Turn the RuntimeWarnings RPi.GPIO also gives on or off."""
    _state.warnings = bool(flag)


def setup(
    channel: Channel,
    direction: int,
    pull_up_down: int = PUD_OFF,
    initial: Optional[int] = None,
) -> None:
    """Set a channel (or a list of channels) up as ``GPIO.IN`` or ``GPIO.OUT``.

    Inputs take ``pull_up_down`` (``PUD_OFF``, ``PUD_UP``, ``PUD_DOWN``).
    Outputs take ``initial`` and start ``LOW`` when it is not given.
    """
    _state.setup(channel, direction, pull_up_down, initial)


def input(channel: int) -> int:  # noqa: A001 - RPi.GPIO's name
    """Read a set-up channel: ``GPIO.HIGH`` (1) or ``GPIO.LOW`` (0)."""
    return _state.input(channel)


def output(channel: Channel, value: Any) -> None:
    """Drive output channel(s). ``value`` may be a list matching ``channel``."""
    _state.output(channel, value)


def cleanup(channel: Optional[Channel] = None) -> None:
    """Return channels this program set up to inputs without pulls and release them.

    With no argument, cleans up every channel and resets the numbering mode.
    """
    _state.cleanup(channel)


def gpio_function(channel: int) -> int:
    """``GPIO.IN``, ``GPIO.OUT`` or ``GPIO.UNKNOWN`` (held by another program/driver)."""
    return _state.gpio_function(channel)


# -- edge detection and PWM ------------------------------------------------------------


# The first argument of add_event_detect and add_event_callback is named ``gpio``,
# as in RPi.GPIO, so calls that pass it by keyword work unchanged.
def add_event_detect(
    gpio: int,
    edge: int,
    callback: Optional[Callable[[int], Any]] = None,
    bouncetime: Optional[int] = None,
) -> None:
    """Watch an input for ``GPIO.RISING``, ``GPIO.FALLING`` or ``GPIO.BOTH`` edges.

    ``callback(channel)`` runs on a background thread for each edge.
    ``bouncetime`` (ms) ignores edges that follow an accepted one too quickly,
    as a bouncing button makes. Use ``event_detected()`` to poll instead.
    """
    _state.add_event_detect(gpio, edge, callback, bouncetime)


def remove_event_detect(channel: int) -> None:
    """Stop watching a channel for edges."""
    _state.remove_event_detect(channel)


def event_detected(channel: int) -> bool:
    """True once if an edge happened since the last call (needs ``add_event_detect``)."""
    return _state.event_detected(channel)


def add_event_callback(gpio: int, callback: Callable[[int], Any]) -> None:
    """Add another callback to a channel watched with ``add_event_detect``."""
    _state.add_event_callback(gpio, callback)


def wait_for_edge(
    channel: int,
    edge: int,
    bouncetime: Optional[int] = None,
    timeout: Optional[int] = None,
) -> Optional[int]:
    """Block until an edge on an input; returns ``channel``.

    With ``timeout`` (ms), returns ``None`` if no edge came in time.
    """
    return _state.wait_for_edge(channel, edge, bouncetime, timeout)


class PWM(SoftPWM):
    """Software PWM on an output channel, as RPi.GPIO's ``GPIO.PWM``::

        GPIO.setup(18, GPIO.OUT)
        led = GPIO.PWM(18, 100)      # 100 Hz
        led.start(25)                # 25 % duty cycle
        led.ChangeDutyCycle(75)
        led.stop()

    Timing comes from the operating system, so expect some jitter: fine for
    LEDs, motors and buzzers, usable for servos.
    """

    def __init__(self, channel: int, frequency: float) -> None:
        super().__init__(_state, channel, frequency)


# -- FigLab extensions ---------------------------------------------------------------


def configure(board: Optional[str] = None, backend: Optional[str] = None) -> None:
    """Pick the board and/or backend instead of detecting them.

    ``board`` is a board id (see ``python -m FigLab.GPIO boards``). ``backend``
    is ``"auto"``, ``"gpiod"`` or ``"simulation"``. The environment variables
    ``FIGLAB_GPIO_BOARD`` and ``FIGLAB_GPIO_BACKEND`` do the same. Call before
    ``setup()``.
    """
    _state.configure(board=board, backend=backend)


def board_info() -> Dict[str, Any]:
    """The detected board, its GPIO chips, how well it's verified, and the backend."""
    return _state.board_info()


def pin_info(channel: int) -> Dict[str, Any]:
    """Everything known about one channel: mapping, functions and current state."""
    return _state.pin_info(channel)


def active_channels() -> List[Dict[str, Any]]:
    """The channels this program has set up, with direction, pull and level."""
    return _state.active_channels()


def simulator() -> SimulationBackend:
    """The simulation backend, to drive inputs and read outputs in tests."""
    return _state.simulator()


def __getattr__(name: str) -> Any:
    # RPi.GPIO exposes board facts as module attributes. Computing them lazily
    # keeps `import FigLab.GPIO` free of side effects and errors.
    if name in ("RPI_INFO", "BOARD_INFO"):
        board = _state.board()
        return {
            "P1_REVISION": 3,
            "REVISION": "unknown",
            "TYPE": board.name,
            "MANUFACTURER": board.manufacturer,
            "PROCESSOR": board.soc,
            "RAM": "unknown",
        }
    if name == "RPI_REVISION":
        _state.board()
        return 3
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "BCM",
    "BOARD",
    "BOTH",
    "FALLING",
    "HARD_PWM",
    "HIGH",
    "I2C",
    "IN",
    "LOW",
    "OUT",
    "PUD_DOWN",
    "PUD_OFF",
    "PUD_UP",
    "PWM",
    "RISING",
    "SERIAL",
    "SPI",
    "UNKNOWN",
    "VERSION",
    "BackendUnavailableError",
    "BoardMismatchError",
    "ChannelInUseError",
    "FeatureNotAvailableError",
    "GPIOError",
    "GPIOPermissionError",
    "InvalidChannelError",
    "UnsupportedBoardError",
    "active_channels",
    "add_event_callback",
    "add_event_detect",
    "board_info",
    "cleanup",
    "configure",
    "event_detected",
    "getmode",
    "gpio_function",
    "input",
    "output",
    "pin_info",
    "remove_event_detect",
    "setmode",
    "setup",
    "setwarnings",
    "simulator",
    "wait_for_edge",
]
