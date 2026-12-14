"""Process-wide GPIO state behind the public functions.

Channels are tracked by physical pin, so switching numbering modes can never
make one pin look like two. Nothing here touches a line until setup().
"""

from __future__ import annotations

import operator
import re
import selectors
import threading
import time
import warnings
import weakref
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Union

from . import _constants as C
from .backends import (
    BACKEND_ENV,
    Backend,
    Direction,
    Edge,
    LineHandle,
    Pull,
    SimulationBackend,
    create_backend,
    resolve_backend_name,
)
from ._events import EventLoop, Watch
from .boards import Board, HeaderPin, get_board
from .detect import BOARD_ENV, detect_board
from .exceptions import (
    BoardMismatchError,
    ChannelInUseError,
    GPIOError,
    GPIOPermissionError,
    InvalidChannelError,
    UnsupportedBoardError,
)

if TYPE_CHECKING:
    from ._pwm import SoftPWM

#: Board simulated when FIGLAB_GPIO_BACKEND=simulation runs on a computer that
#: isn't a supported board and no board was chosen.
DEFAULT_SIMULATED_BOARD = "raspberry-pi-4-b"

MODE_NOT_SET = (
    "Please set pin numbering mode using GPIO.setmode(GPIO.BOARD) or GPIO.setmode(GPIO.BCM)"
)
NOT_SET_UP = "You must setup() the GPIO channel first"
NOT_OUTPUT = "The GPIO channel has not been set up as an OUTPUT"
ALREADY_IN_USE_WARNING = (
    "This channel is already in use, continuing anyway. "
    "Use GPIO.setwarnings(False) to disable warnings."
)
HELD_HIGH_WARNING = (
    "{pin} is held HIGH by the board, so the pull-down can't make it read LOW. "
    "Wire the button to GND and use pull_up_down=GPIO.PUD_UP instead. "
    "Use GPIO.setwarnings(False) to disable warnings."
)
NOTHING_TO_CLEAN_UP = (
    "No channels have been set up yet - nothing to clean up!  "
    "Try cleaning up at the end of your program instead!"
)

NOT_INPUT = "You must setup() the GPIO channel as an input first"
BAD_EDGE = "The edge must be set to RISING, FALLING or BOTH"
BAD_BOUNCETIME = "Bouncetime must be greater than 0"
BAD_TIMEOUT = "Timeout must be greater than 0"
EDGE_CONFLICT = "Conflicting edge detection already enabled for this GPIO channel"
WAIT_CONFLICT = "Conflicting edge detection events already exist for this GPIO channel"
NO_EVENT_DETECT = "Add event detection using add_event_detect first before adding a callback"
NOT_CALLABLE = "Parameter must be callable"

_EDGES = {C.RISING: Edge.RISING, C.FALLING: Edge.FALLING, C.BOTH: Edge.BOTH}

_GPIO_NAME = re.compile(r"GPIO\d+$")

Channel = Union[int, Sequence[int]]


@dataclass
class _Channel:
    pin: HeaderPin
    handle: LineHandle
    direction: Direction
    pull: Pull


def _channel_list(channel: Any) -> List[Any]:
    if isinstance(channel, (list, tuple)):
        return list(channel)
    return [channel]


def _as_int(value: Any, what: str) -> int:
    if isinstance(value, bool):
        return int(value)
    try:
        return operator.index(value)
    except TypeError:
        raise ValueError(f"{what} must be an integer, got {value!r}") from None


def _level(value: Any) -> int:
    try:
        return 1 if _as_int(value, "Output value") else 0
    except ValueError:
        raise ValueError(f"Invalid output state {value!r}: use GPIO.HIGH, GPIO.LOW, "
                         "True, False, 1 or 0") from None


def describe(pin: HeaderPin) -> str:
    return f"BCM {pin.bcm} (pin {pin.physical}, {pin.soc_name})"


class Controller:
    def __init__(self, root: str = "/", env: Optional[Mapping[str, str]] = None) -> None:
        self._lock = threading.RLock()
        self._root = root
        self._env = env
        self.mode: Optional[int] = None
        self.warnings = True
        self._board_id: Optional[str] = None
        self._backend_name: Optional[str] = None
        self._board: Optional[Board] = None
        self._backend: Optional[Backend] = None
        self._channels: Dict[int, _Channel] = {}
        # Keyed by physical pin, like _channels.
        self._events = EventLoop(self._lock)
        self._watches: Dict[int, Watch] = {}
        self._waiting: Set[int] = set()  # pins in wait_for_edge()
        self._last_wait_ns: Dict[int, int] = {}  # wait_for_edge bounce time
        self._pwms: "weakref.WeakValueDictionary[int, SoftPWM]" = weakref.WeakValueDictionary()

    # -- configuration -------------------------------------------------------

    @property
    def _environ(self) -> Mapping[str, str]:
        import os

        return os.environ if self._env is None else self._env

    def configure(self, board: Optional[str] = None, backend: Optional[str] = None) -> None:
        with self._lock:
            if self._channels:
                raise GPIOError(
                    "GPIO.configure() can't change the board or backend while channels are "
                    "set up; call GPIO.cleanup() first"
                )
            if backend is not None:
                resolve_backend_name(backend)  # validate
            if board is not None:
                try:
                    get_board(board)
                except KeyError as e:
                    raise ValueError(str(e.args[0])) from None
            self._close_backend()
            self._board = None
            self._board_id = board
            self._backend_name = backend

    def _backend_choice(self) -> str:
        return resolve_backend_name(self._backend_name, self._environ)

    def board(self) -> Board:
        with self._lock:
            if self._board is None:
                self._board = self._select_board()
            return self._board

    def _select_board(self) -> Board:
        if self._board_id is not None:
            return get_board(self._board_id)
        try:
            return detect_board(self._root, self._environ)
        except UnsupportedBoardError:
            if self._backend_choice() == "simulation" and not self._environ.get(BOARD_ENV):
                return get_board(DEFAULT_SIMULATED_BOARD)
            raise

    def backend(self) -> Backend:
        with self._lock:
            if self._backend is None:
                self._backend = create_backend(self._backend_choice(), self.board())
            return self._backend

    def _close_backend(self) -> None:
        if self._backend is not None:
            self._backend.close()
            self._backend = None

    # -- numbering -------------------------------------------------------------

    def setmode(self, mode: int) -> None:
        with self._lock:
            if mode not in (C.BCM, C.BOARD):
                raise ValueError("An invalid mode was passed to setmode()")
            if self.mode is not None and mode != self.mode:
                raise ValueError("A different mode has already been set!")
            self.mode = mode

    def resolve(self, channel: Any) -> HeaderPin:
        if self.mode is None:
            raise GPIOError(MODE_NOT_SET)
        if isinstance(channel, bool) or not hasattr(channel, "__index__"):
            raise InvalidChannelError(
                f"Channel must be an integer or list/tuple of integers, got {channel!r}"
            )
        number = operator.index(channel)
        board = self.board()
        if self.mode == C.BCM:
            pin = board.by_bcm(number)
            if pin is None:
                raise InvalidChannelError(
                    f"The channel sent is invalid: BCM {number} is not on the "
                    f"{board.name} header (BCM numbers 0-27 are)"
                )
            return pin
        pin = board.by_physical(number)
        if pin is None:
            raise InvalidChannelError(
                f"The channel sent is invalid: there is no pin {number} on the 40-pin header"
            )
        if not pin.is_gpio:
            raise InvalidChannelError(
                f"The channel sent is invalid: pin {number} is {pin.kind.value}, not a GPIO"
            )
        return pin

    # -- setup / io --------------------------------------------------------------

    def setup(
        self,
        channel: Channel,
        direction: int,
        pull_up_down: int = C.PUD_OFF,
        initial: Optional[int] = None,
    ) -> None:
        with self._lock:
            if direction not in (C.IN, C.OUT):
                raise ValueError("An invalid direction was passed to setup()")
            pulls = {C.PUD_OFF: Pull.OFF, C.PUD_UP: Pull.UP, C.PUD_DOWN: Pull.DOWN}
            if pull_up_down not in pulls:
                raise ValueError(
                    "Invalid value for pull_up_down - should be either PUD_OFF, PUD_UP or "
                    "PUD_DOWN"
                )
            pull = pulls[pull_up_down]
            if direction == C.OUT and pull is not Pull.OFF:
                raise ValueError("pull_up_down parameter is not valid for outputs")
            if direction == C.IN and initial is not None:
                raise ValueError("initial parameter is not valid for inputs")
            value: Optional[int] = None
            if direction == C.OUT:
                value = 0 if initial is None else _level(initial)
            pins = [self.resolve(c) for c in _channel_list(channel)]
            d = Direction.OUTPUT if direction == C.OUT else Direction.INPUT
            opened: List[int] = []
            try:
                for pin in pins:
                    if pin.physical not in self._channels:
                        opened.append(pin.physical)
                    self._setup_one(pin, d, pull, value)
            except BaseException:
                # Don't leave half of a list set up: give back the lines this
                # call requested (channels set up earlier stay as they were).
                for physical in opened:
                    ch = self._channels.pop(physical, None)
                    if ch is not None:
                        self._release(ch)
                raise

    def _setup_one(self, pin: HeaderPin, direction: Direction, pull: Pull,
                   value: Optional[int]) -> None:
        assert pin.chip is not None and pin.line is not None
        if pin.held_high and direction is Direction.INPUT and pull is Pull.DOWN and self.warnings:
            warnings.warn(HELD_HIGH_WARNING.format(pin=describe(pin)), RuntimeWarning,
                          stacklevel=4)
        existing = self._channels.get(pin.physical)
        if existing is not None:
            if direction is Direction.OUTPUT:
                self._stop_events(pin.physical)  # outputs have no edges
            else:
                self._stop_pwm(pin.physical)  # PWM can't drive an input
            existing.handle.reconfigure(direction, pull, value)
            existing.direction, existing.pull = direction, pull
            return
        backend = self.backend()
        info = backend.line_info(pin.chip, pin.line)
        if info.used:
            raise ChannelInUseError(describe(pin), info.consumer)
        if (
            pin.line_name
            and info.name
            and _GPIO_NAME.match(info.name)
            and info.name != pin.line_name
        ):
            raise BoardMismatchError(
                f"{describe(pin)} should be kernel line '{pin.line_name}' but line "
                f"{pin.line} of '{pin.chip}' is named '{info.name}'. The board definition "
                "doesn't match this kernel; refusing to drive a possibly wrong pin."
            )
        if info.direction is Direction.OUTPUT and self.warnings:
            warnings.warn(ALREADY_IN_USE_WARNING, RuntimeWarning, stacklevel=4)
        handle = backend.open_line(
            pin.chip,
            pin.line,
            direction=direction,
            pull=pull,
            value=value,
            description=describe(pin),
        )
        self._channels[pin.physical] = _Channel(pin, handle, direction, pull)

    def _set_up_channel(self, channel: Any) -> _Channel:
        pin = self.resolve(channel)
        ch = self._channels.get(pin.physical)
        if ch is None:
            raise GPIOError(NOT_SET_UP)
        return ch

    def input(self, channel: int) -> int:
        with self._lock:
            return self._set_up_channel(channel).handle.get()

    def output(self, channel: Channel, value: Any) -> None:
        with self._lock:
            channels = _channel_list(channel)
            if isinstance(value, (list, tuple)):
                values = list(value)
                if len(values) != len(channels):
                    raise RuntimeError("Number of channels != number of values")
            else:
                values = [value] * len(channels)
            levels = [_level(v) for v in values]
            targets = []
            for c in channels:
                ch = self._set_up_channel(c)
                if ch.direction is not Direction.OUTPUT:
                    raise GPIOError(NOT_OUTPUT)
                targets.append(ch)
            for ch, level in zip(targets, levels):
                ch.handle.set(level)

    # -- cleanup -------------------------------------------------------------------

    def cleanup(self, channel: Optional[Channel] = None) -> None:
        with self._lock:
            if channel is None:
                if not self._channels and self.warnings:
                    warnings.warn(NOTHING_TO_CLEAN_UP, RuntimeWarning, stacklevel=3)
                targets = list(self._channels)
            else:
                targets = [self.resolve(c).physical for c in _channel_list(channel)]
            errors: List[BaseException] = []
            for physical in targets:
                # Stop what drives or watches the line before giving it back.
                self._stop_pwm(physical)
                self._stop_events(physical)
                ch = self._channels.pop(physical, None)
                if ch is not None:
                    errors.extend(self._release(ch))
            if channel is None:
                self.mode = None
                self._last_wait_ns.clear()
                try:
                    self._close_backend()
                except Exception as e:
                    errors.append(e)
        if channel is None:
            # Outside the lock: the event thread may be waiting for it.
            self._events.close()
        if errors:
            raise errors[0]

    def _stop_pwm(self, physical: int) -> None:
        pwm = self._pwms.pop(physical, None)
        if pwm is not None:
            pwm.stop()

    def _stop_events(self, physical: int) -> None:
        w = self._watches.pop(physical, None)
        if w is not None:
            self._events.unwatch(w)
            try:
                w.handle.set_edge(Edge.NONE)
            except Exception:
                pass

    # -- edge detection -------------------------------------------------------------

    @staticmethod
    def _edge(edge: Any) -> Edge:
        try:
            return _EDGES[edge]
        except (KeyError, TypeError):
            raise ValueError(BAD_EDGE) from None

    @staticmethod
    def _bounce_ms(bouncetime: Any) -> Optional[int]:
        # RPi.GPIO's default is a negative sentinel meaning "none".
        if bouncetime is None or bouncetime == -666:
            return None
        ms = _as_int(bouncetime, "bouncetime")
        if ms <= 0:
            raise ValueError(BAD_BOUNCETIME)
        return ms

    def _input_channel(self, channel: Any) -> _Channel:
        pin = self.resolve(channel)
        ch = self._channels.get(pin.physical)
        if ch is None or ch.direction is not Direction.INPUT:
            raise GPIOError(NOT_INPUT)
        return ch

    @staticmethod
    def _set_edge(ch: _Channel, edge: Edge) -> None:
        try:
            ch.handle.set_edge(edge)
        except GPIOPermissionError:
            raise
        except GPIOError as e:
            raise GPIOError(f"Failed to add edge detection on {describe(ch.pin)}: {e}") from e

    def add_event_detect(self, channel: Any, edge: Any,
                         callback: Optional[Callable[[int], Any]] = None,
                         bouncetime: Any = None) -> None:
        e = self._edge(edge)
        bounce = self._bounce_ms(bouncetime)
        if callback is not None and not callable(callback):
            raise TypeError(NOT_CALLABLE)
        with self._lock:
            ch = self._input_channel(channel)
            physical = ch.pin.physical
            if physical in self._watches or physical in self._waiting:
                raise GPIOError(EDGE_CONFLICT)
            self._set_edge(ch, e)
            w = Watch(ch.handle, operator.index(channel), e, bounce)
            if callback is not None:
                w.callbacks.append(callback)
            try:
                self._events.watch(w)
            except BaseException:
                ch.handle.set_edge(Edge.NONE)
                raise
            self._watches[physical] = w

    def remove_event_detect(self, channel: Any) -> None:
        with self._lock:
            self._stop_events(self.resolve(channel).physical)

    def event_detected(self, channel: Any) -> bool:
        with self._lock:
            w = self._watches.get(self.resolve(channel).physical)
            if w is None:
                return False
            detected, w.detected = w.detected, False
            return detected

    def add_event_callback(self, channel: Any, callback: Callable[[int], Any]) -> None:
        if not callable(callback):
            raise TypeError(NOT_CALLABLE)
        with self._lock:
            w = self._watches.get(self.resolve(channel).physical)
            if w is None:
                raise GPIOError(NO_EVENT_DETECT)
            w.callbacks.append(callback)

    def wait_for_edge(self, channel: Any, edge: Any, bouncetime: Any = None,
                      timeout: Any = None) -> Optional[int]:
        """Block until the edge; returns ``channel``, or None after ``timeout`` ms.

        The lock is not held while waiting, so other threads (callbacks, PWM)
        keep working.
        """
        e = self._edge(edge)
        bounce_ns = (self._bounce_ms(bouncetime) or 0) * 1_000_000
        deadline: Optional[float] = None
        if timeout is not None and timeout != -1:
            ms = _as_int(timeout, "timeout")
            if ms <= 0:
                raise ValueError(BAD_TIMEOUT)
            deadline = time.monotonic() + ms / 1000
        with self._lock:
            ch = self._input_channel(channel)
            physical = ch.pin.physical
            if physical in self._watches or physical in self._waiting:
                raise GPIOError(WAIT_CONFLICT)
            self._set_edge(ch, e)
            self._waiting.add(physical)
            fd = ch.handle.fileno()
        sel = selectors.DefaultSelector()
        try:
            sel.register(fd, selectors.EVENT_READ)
            while True:
                wait = 0.5  # wake now and then to notice a cleanup() from another thread
                if deadline is not None:
                    wait = min(wait, deadline - time.monotonic())
                    if wait <= 0:
                        return None
                ready = sel.select(wait)
                with self._lock:
                    if self._channels.get(physical) is not ch:
                        return None  # cleaned up meanwhile
                    if not ready:
                        continue
                    events = ch.handle.read_events()
                    for ev in events:
                        last = self._last_wait_ns.get(physical)
                        if not e.matches(ev.rising) or (
                                last is not None and ev.timestamp_ns - last < bounce_ns):
                            continue
                        self._last_wait_ns[physical] = ev.timestamp_ns
                        return operator.index(channel)
        finally:
            sel.close()
            with self._lock:
                self._waiting.discard(physical)
                if self._channels.get(physical) is ch:
                    try:
                        ch.handle.set_edge(Edge.NONE)
                    except Exception:
                        pass

    # -- PWM (used by _pwm.SoftPWM) ----------------------------------------------------

    def _add_pwm(self, pwm: "SoftPWM", channel: Any) -> None:
        from ._pwm import ALREADY_EXISTS, NOT_AN_OUTPUT

        with self._lock:
            pin = self.resolve(channel)
            ch = self._channels.get(pin.physical)
            if ch is None or ch.direction is not Direction.OUTPUT:
                raise GPIOError(NOT_AN_OUTPUT)
            if pin.physical in self._pwms:
                raise GPIOError(ALREADY_EXISTS)
            pwm._physical = pin.physical
            pwm._handle = ch.handle
            self._pwms[pin.physical] = pwm

    def _check_pwm(self, pwm: "SoftPWM") -> None:
        """Before start(): the PWM's channel must still be its output."""
        from ._pwm import NOT_AN_OUTPUT

        physical = pwm._physical
        ch = self._channels.get(physical) if physical is not None else None
        if (ch is None or ch.direction is not Direction.OUTPUT or ch.handle is not pwm._handle
                or self._pwms.get(physical) is not pwm):
            raise GPIOError(NOT_AN_OUTPUT)

    def _remove_pwm(self, pwm: "SoftPWM") -> None:
        with self._lock:
            physical = pwm._physical
            if physical is not None and self._pwms.get(physical) is pwm:
                del self._pwms[physical]

    @staticmethod
    def _release(ch: _Channel) -> List[BaseException]:
        """Make the line a plain input so nothing stays driven, then release it.

        The release runs even if reconfiguring fails or is interrupted; errors
        are returned so the caller can carry on with other lines.
        """
        errors: List[BaseException] = []
        try:
            ch.handle.reconfigure(Direction.INPUT, Pull.OFF, None)
        except Exception as e:
            errors.append(e)
        finally:
            try:
                ch.handle.release()
            except Exception as e:
                errors.append(e)
        return errors

    # -- inspection ------------------------------------------------------------------

    def gpio_function(self, channel: int) -> int:
        with self._lock:
            pin = self.resolve(channel)
            ch = self._channels.get(pin.physical)
            if ch is not None:
                return C.OUT if ch.direction is Direction.OUTPUT else C.IN
            assert pin.chip is not None and pin.line is not None
            info = self.backend().line_info(pin.chip, pin.line)
            if info.used:
                return C.UNKNOWN
            if info.direction is Direction.OUTPUT:
                return C.OUT
            if info.direction is Direction.INPUT:
                return C.IN
            return C.UNKNOWN

    def pin_info(self, channel: int, *, kernel: bool = True) -> Dict[str, Any]:
        with self._lock:
            pin = self.resolve(channel)
            ch = self._channels.get(pin.physical)
            out: Dict[str, Any] = {
                "physical": pin.physical,
                "bcm": pin.bcm,
                "soc_name": pin.soc_name,
                "chip": pin.chip,
                "line": pin.line,
                "functions": list(pin.functions),
                "notes": pin.notes,
                "held_high": pin.held_high,
                "set_up": ch is not None,
                "edge_detection": (self._watches[pin.physical].edge.value
                                   if pin.physical in self._watches else None),
                "pwm": self._pwm_info(pin.physical),
                "direction": ch.direction.value if ch else None,
                "pull": ch.pull.value if ch else None,
                "value": ch.handle.get() if ch else None,
            }
            if kernel and ch is None:
                assert pin.chip is not None and pin.line is not None
                info = self.backend().line_info(pin.chip, pin.line)
                out["kernel"] = {
                    "used": info.used,
                    "consumer": info.consumer,
                    "direction": info.direction.value if info.direction else None,
                    "name": info.name,
                }
            return out

    def _pwm_info(self, physical: int) -> Optional[Dict[str, Any]]:
        pwm = self._pwms.get(physical)
        if pwm is None:
            return None
        return {"frequency": pwm.frequency, "duty_cycle": pwm.duty_cycle,
                "running": pwm.running}

    def active_channels(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                {
                    "physical": ch.pin.physical,
                    "bcm": ch.pin.bcm,
                    "direction": ch.direction.value,
                    "pull": ch.pull.value,
                    "value": ch.handle.get(),
                }
                for _, ch in sorted(self._channels.items())
            ]

    def board_info(self) -> Dict[str, Any]:
        with self._lock:
            board = self.board()
            info: Dict[str, Any] = {
                "id": board.id,
                "name": board.name,
                "manufacturer": board.manufacturer,
                "soc": board.soc,
                "compatibles": list(board.compatibles),
                "gpio_chips": list(board.chips),
                "verification": board.verification.value,
                "notes": list(board.notes),
                "logic_level": "3.3V (header pins are NOT 5V tolerant)",
            }
            try:
                backend = self.backend()
                info["backend"] = backend.name
                info["simulated"] = backend.simulated
            except GPIOError as e:
                info["backend"] = None
                info["backend_error"] = str(e)
                info["simulated"] = False
            return info

    def simulator(self) -> SimulationBackend:
        backend = self.backend()
        if not isinstance(backend, SimulationBackend):
            raise GPIOError(
                f"GPIO.simulator() needs the simulation backend (set {BACKEND_ENV}=simulation "
                'or call GPIO.configure(backend="simulation") first)'
            )
        return backend
