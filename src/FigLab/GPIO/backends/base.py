"""The interface every backend implements.

A backend knows nothing about BCM or BOARD numbers: it opens a line given a
gpiochip label and an offset. The public API translates channels first.
"""

from __future__ import annotations

import abc
import time
from dataclasses import dataclass
from enum import Enum
from typing import List, Optional, Tuple

CONSUMER = "FigLab.GPIO"


class Direction(str, Enum):
    INPUT = "input"
    OUTPUT = "output"


class Pull(str, Enum):
    OFF = "off"
    UP = "up"
    DOWN = "down"


class Edge(str, Enum):
    NONE = "none"
    RISING = "rising"
    FALLING = "falling"
    BOTH = "both"

    def matches(self, rising: bool) -> bool:
        return self is Edge.BOTH or self is (Edge.RISING if rising else Edge.FALLING)


@dataclass(frozen=True)
class EdgeEvent:
    """One edge the kernel saw on an input."""

    rising: bool
    #: When it happened, in nanoseconds. Only differences are meaningful.
    timestamp_ns: int


@dataclass(frozen=True)
class LineInfo:
    """What the kernel says about a line we have not necessarily requested."""

    used: bool
    consumer: Optional[str]
    direction: Optional[Direction]
    name: Optional[str]


class LineHandle(abc.ABC):
    """One requested line. Only the backend that created it may use it."""

    @abc.abstractmethod
    def reconfigure(self, direction: Direction, pull: Pull, value: Optional[int]) -> None:
        """Change direction/pull. ``value`` is the level for outputs.

        An input keeps the edge detection set with :meth:`set_edge`; an output
        has none.
        """

    @abc.abstractmethod
    def set_edge(self, edge: Edge) -> None:
        """Start (or with ``Edge.NONE`` stop) queueing edge events on this input.

        Events queued before the call are discarded.
        """

    @abc.abstractmethod
    def fileno(self) -> int:
        """A file descriptor that is readable while events are queued."""

    def pwm_target(self) -> Optional[Tuple[int, str]]:
        """A file descriptor and mode for the PWM helper process to drive this
        output with (see ``_pwm_worker.py``), or None to time PWM in a thread."""
        return None

    @abc.abstractmethod
    def read_events(self) -> List[EdgeEvent]:
        """The queued events, oldest first, without waiting ([] if none)."""

    @abc.abstractmethod
    def get(self) -> int: ...

    @abc.abstractmethod
    def set(self, value: int) -> None: ...

    @abc.abstractmethod
    def release(self) -> None:
        """Give the line back to the kernel. Safe to call twice."""


class Backend(abc.ABC):
    #: Short name shown in board_info(), e.g. "gpiod-v2" or "simulation".
    name: str = "?"
    #: True when no real hardware is touched.
    simulated: bool = False

    @abc.abstractmethod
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
        """Request a line. ``description`` (e.g. "BCM 17 (pin 11)") is used in errors."""

    @abc.abstractmethod
    def line_info(self, chip: str, line: int) -> LineInfo: ...

    def close(self) -> None:
        """Release backend resources (open chips). Lines must be released first."""


#: How long after turning on edge detection the interrupt takes to settle.
ARMING_GLITCH_WINDOW = 0.002


def drop_arming_glitch(handle: "LineHandle", old: Edge, new: Edge) -> None:
    """Let a newly turned-on interrupt settle, and throw away the rising edge
    some SoCs report when edge detection is turned on while the pin is HIGH.

    On the Orange Pi 4 Pro that edge comes every time, 15-70 us after the
    request (the pin's mux switching to its interrupt function), and edges in
    the first moments can be missed. A real rising edge can't come while the
    pin is HIGH unless it first went LOW, so all that is lost is an edge within
    ARMING_GLITCH_WINDOW of turning detection on.
    """
    if old is not Edge.NONE or new is Edge.NONE:
        return
    was_high = handle.get() == 1
    time.sleep(ARMING_GLITCH_WINDOW)
    if was_high and new in (Edge.RISING, Edge.BOTH):
        handle.read_events()
