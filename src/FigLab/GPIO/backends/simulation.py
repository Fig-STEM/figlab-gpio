"""An in-memory backend for tests, CI and learning without hardware.

It is only used when asked for (``FIGLAB_GPIO_BACKEND=simulation`` or
``GPIO.configure(backend="simulation")``); FigLab.GPIO never falls back to it
on its own. It simulates one board's lines, so channel validation, numbering
and "line in use" errors behave as on that board.

Simulated electrical behaviour, kept deliberately simple:

* an input reads what :meth:`SimulationBackend.set_input` drives it to, or the
  output it is wired to with :meth:`SimulationBackend.connect`;
* an undriven input reads its pull (up = 1, down = 0) and 0 with no pull
  (a real floating pin reads unpredictably);
* an output reads back the level it drives;
* an input with edge detection queues an event whenever its level changes.
"""

from __future__ import annotations

import socket
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Tuple

from ..boards import Board
from ..exceptions import BackendUnavailableError, ChannelInUseError, GPIOError, InvalidChannelError
from .base import CONSUMER, Backend, Direction, Edge, EdgeEvent, LineHandle, LineInfo, Pull

_Key = Tuple[str, int]

#: How many operations :attr:`SimulationBackend.history` keeps (PWM adds two
#: per period, so it must not grow forever).
HISTORY_LIMIT = 200_000


@dataclass
class _HwState:
    """What the simulated pin hardware is doing, whether or not it's requested."""

    direction: Direction = Direction.INPUT
    pull: Pull = Pull.OFF
    value: int = 0


@dataclass
class _Event:
    op: str
    chip: str
    line: int
    detail: Dict[str, object] = field(default_factory=dict)
    #: time.monotonic_ns() when it happened
    t: int = field(default_factory=time.monotonic_ns)


class _Line(LineHandle):
    def __init__(self, backend: "SimulationBackend", key: _Key, description: str) -> None:
        self._backend = backend
        self._key: Optional[_Key] = key
        self._description = description
        self.edge = Edge.NONE
        self.events: List[EdgeEvent] = []
        # A socket pair (not a pipe) so selectors also work on Windows.
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._wake_w.setblocking(False)

    def _k(self) -> _Key:
        if self._key is None:
            raise GPIOError(f"{self._description} has been released")
        return self._key

    def reconfigure(self, direction: Direction, pull: Pull, value: Optional[int]) -> None:
        b = self._backend
        with b._lock:
            key = self._k()
            before = b._levels()
            hw = b._hw.setdefault(key, _HwState())
            hw.direction, hw.pull = direction, pull
            if direction is Direction.OUTPUT:
                hw.value = 1 if value else 0
                self.edge = Edge.NONE
            b._log("reconfigure", key, direction=direction.value, pull=pull.value, value=value)
            b._changed(before)

    def set_edge(self, edge: Edge) -> None:
        b = self._backend
        with b._lock:
            key = self._k()
            if b._hw.get(key, _HwState()).direction is not Direction.INPUT:
                raise GPIOError(f"{self._description} must be an input to detect edges")
            self.edge = edge
            self._drain()
            b._log("edge", key, edge=edge.value)

    def fileno(self) -> int:
        self._k()
        return self._wake_r.fileno()

    def read_events(self) -> List[EdgeEvent]:
        with self._backend._lock:
            self._k()
            return self._drain()

    def _drain(self) -> List[EdgeEvent]:
        events, self.events = self.events, []
        try:
            while self._wake_r.recv(4096):
                pass
        except (BlockingIOError, InterruptedError):
            pass
        return events

    def _queue(self, rising: bool) -> None:
        self.events.append(EdgeEvent(rising=rising, timestamp_ns=time.monotonic_ns()))
        try:
            self._wake_w.send(b"!")
        except (BlockingIOError, InterruptedError):
            pass  # the buffer is full of wake-ups already

    def get(self) -> int:
        with self._backend._lock:
            return self._backend._level(self._k())

    def set(self, value: int) -> None:
        b = self._backend
        with b._lock:
            key = self._k()
            hw = b._hw[key]
            if hw.direction is not Direction.OUTPUT:
                raise GPIOError(f"{self._description} is not an output")
            before = b._levels()
            hw.value = 1 if value else 0
            b._log("set", key, value=hw.value)
            b._changed(before)

    def release(self) -> None:
        b = self._backend
        with b._lock:
            key, self._key = self._key, None
            if key is not None:
                b._requested.pop(key, None)
                b._handles.pop(key, None)
                b._log("release", key)
                self._wake_r.close()
                self._wake_w.close()


class SimulationBackend(Backend):
    name = "simulation"
    simulated = True

    def __init__(self, board: Board) -> None:
        self.board = board
        self._chips = set(board.chips)
        self._lock = threading.RLock()
        self._hw: Dict[_Key, _HwState] = {}
        self._requested: Dict[_Key, str] = {}
        self._handles: Dict[_Key, _Line] = {}
        self._claimed: Dict[_Key, str] = {}
        self._external: Dict[_Key, int] = {}
        self._wires: Dict[_Key, _Key] = {}  # input -> the output driving it
        #: Every operation on a line, oldest first (the last HISTORY_LIMIT).
        #: Tests use it to check, for example, that importing the module
        #: touches no pins, or a PWM's timing.
        self.history: Deque[_Event] = deque(maxlen=HISTORY_LIMIT)

    # -- Backend interface -------------------------------------------------

    def open_line(
        self,
        chip: str,
        line: int,
        *,
        direction: Direction,
        pull: Pull,
        value: Optional[int],
        description: str,
    ) -> LineHandle:
        with self._lock:
            if chip not in self._chips:
                raise BackendUnavailableError(
                    f"GPIO chip '{chip}' is not part of the simulated {self.board.name}"
                )
            key = (chip, line)
            if key in self._claimed:
                raise ChannelInUseError(description, self._claimed[key])
            if key in self._requested:
                raise ChannelInUseError(description, self._requested[key])
            self._requested[key] = CONSUMER
            handle = _Line(self, key, description)
            self._handles[key] = handle
            self._log("request", key)
            handle.reconfigure(direction, pull, value)
            return handle

    def line_info(self, chip: str, line: int) -> LineInfo:
        with self._lock:
            key = (chip, line)
            consumer = self._claimed.get(key) or self._requested.get(key)
            hw = self._hw.get(key, _HwState())
            pin = next((p for p in self.board.gpio_pins() if (p.chip, p.line) == key), None)
            return LineInfo(
                used=consumer is not None,
                consumer=consumer,
                direction=hw.direction,
                name=pin.line_name if pin else None,
            )

    # -- Controls for tests and demos (BCM numbers) ------------------------

    def _key_for_bcm(self, bcm: int) -> _Key:
        pin = self.board.by_bcm(bcm)
        if pin is None:
            raise InvalidChannelError(f"BCM {bcm} is not on the {self.board.name} header")
        assert pin.chip is not None and pin.line is not None
        return (pin.chip, pin.line)

    def set_input(self, bcm: int, value: Optional[int]) -> None:
        """Drive a pin from outside (a button, a sensor). ``None`` stops driving it."""
        key = self._key_for_bcm(bcm)
        with self._lock:
            before = self._levels()
            if value is None:
                self._external.pop(key, None)
            else:
                self._external[key] = 1 if value else 0
            self._changed(before)

    def connect(self, out_bcm: int, in_bcm: int) -> None:
        """Wire ``out_bcm`` to ``in_bcm``: while the first is an output, the
        second reads its level (like a jumper wire between them)."""
        src, dst = self._key_for_bcm(out_bcm), self._key_for_bcm(in_bcm)
        with self._lock:
            before = self._levels()
            self._wires[dst] = src
            self._changed(before)

    def disconnect(self, in_bcm: int) -> None:
        dst = self._key_for_bcm(in_bcm)
        with self._lock:
            before = self._levels()
            self._wires.pop(dst, None)
            self._changed(before)

    def level(self, bcm: int) -> int:
        """The level an LED wired to this pin would see."""
        with self._lock:
            return self._level(self._key_for_bcm(bcm))

    def state(self, bcm: int) -> Dict[str, object]:
        key = self._key_for_bcm(bcm)
        with self._lock:
            hw = self._hw.get(key, _HwState())
            handle = self._handles.get(key)
            return {
                "direction": hw.direction.value,
                "pull": hw.pull.value,
                "level": self._level(key),
                "requested": key in self._requested,
                "claimed_by": self._claimed.get(key),
                "edge": handle.edge.value if handle else Edge.NONE.value,
            }

    def claim(self, bcm: int, consumer: str = "kernel") -> None:
        """Pretend another program or driver holds this pin."""
        with self._lock:
            self._claimed[self._key_for_bcm(bcm)] = consumer

    def unclaim(self, bcm: int) -> None:
        with self._lock:
            self._claimed.pop(self._key_for_bcm(bcm), None)

    def set_hardware_state(self, bcm: int, direction: Direction, value: int = 0) -> None:
        """Set what the pin was doing before this program (e.g. left as an output)."""
        key = self._key_for_bcm(bcm)
        with self._lock:
            self._hw[key] = _HwState(direction=direction, value=value)

    def events_for(self, bcm: int, op: str = "set") -> List[_Event]:
        """The history entries of one kind for one pin (e.g. a PWM's writes)."""
        key = self._key_for_bcm(bcm)
        with self._lock:
            return [e for e in self.history if e.op == op and (e.chip, e.line) == key]

    # -- internals ---------------------------------------------------------

    def _level(self, key: _Key) -> int:
        hw = self._hw.get(key, _HwState())
        if hw.direction is Direction.OUTPUT:
            return hw.value
        if key in self._external:
            return self._external[key]
        src = self._wires.get(key)
        if src is not None and self._hw.get(src, _HwState()).direction is Direction.OUTPUT:
            return self._hw[src].value
        return 1 if hw.pull is Pull.UP else 0

    def _levels(self) -> Dict[_Key, int]:
        """The level of every line with edge detection on (before a change)."""
        return {k: self._level(k) for k, h in self._handles.items() if h.edge is not Edge.NONE}

    def _changed(self, before: Dict[_Key, int]) -> None:
        for key, old in before.items():
            new = self._level(key)
            handle = self._handles.get(key)
            if new != old and handle is not None and handle.edge.matches(rising=new == 1):
                handle._queue(rising=new == 1)

    def _log(self, op: str, key: _Key, **detail: object) -> None:
        self.history.append(_Event(op, key[0], key[1], dict(detail)))
