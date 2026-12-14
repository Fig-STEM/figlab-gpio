"""Backend for the libgpiod 1.x Python bindings (``python3-libgpiod`` 1.x).

Raspberry Pi OS bookworm and Ubuntu 24.04 ship libgpiod 1.6, whose Python API
is object-per-line (``chip.get_line(n).request(...)``) instead of 2.x's
settings objects. Pull-up/down needs libgpiod 1.5 or newer.

In 1.x a line belongs to its chip object, so chips stay open until
:meth:`GpiodV1Backend.close`. A line requested for edge events can't be
changed with ``set_config``, so turning edge detection on or off re-requests
the line (it is an input either way, so nothing is driven meanwhile).
"""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import Any, Dict, List, Optional, Tuple

from ..exceptions import BackendUnavailableError, GPIOError, GPIOPermissionError
from ._chips import chip_not_found_message, list_chip_paths, translate_os_error
from .base import (
    CONSUMER,
    Backend,
    Direction,
    Edge,
    EdgeEvent,
    LineHandle,
    LineInfo,
    Pull,
    drop_arming_glitch,
)


class _Line(LineHandle):
    def __init__(self, backend: "GpiodV1Backend", line: Any, path: str, description: str,
                 direction: Direction, pull: Pull) -> None:
        self._backend = backend
        self._line: Optional[Any] = line
        self._path = path
        self._description = description
        self._direction = direction
        self._pull = pull
        self._edge = Edge.NONE

    def _l(self) -> Any:
        if self._line is None:
            raise GPIOError(f"{self._description} has been released")
        return self._line

    def reconfigure(self, direction: Direction, pull: Pull, value: Optional[int]) -> None:
        edge = self._edge if direction is Direction.INPUT else Edge.NONE
        self._apply(direction, pull, value, edge)

    def _apply(self, direction: Direction, pull: Pull, value: Optional[int], edge: Edge) -> None:
        line = self._l()
        typ, flags, default = self._backend._request_args(direction, pull, value, edge)
        events_before_or_after = edge is not Edge.NONE or self._edge is not Edge.NONE
        rerequested = False
        try:
            if hasattr(line, "set_config") and not events_before_or_after:
                line.set_config(typ, flags, default)
            else:  # libgpiod < 1.5, or edge events: re-request (the pin floats for a moment)
                rerequested = True
                line.release()
                try:
                    line.request(consumer=CONSUMER, type=typ, flags=flags, default_val=default)
                except OSError:
                    self._line = None  # the kernel no longer holds it for us
                    raise
        except OSError as e:
            raise translate_os_error(
                e, description=self._description, path=self._path, pull=pull
            ) from e
        old, self._edge = self._edge, edge
        self._direction, self._pull = direction, pull
        # A new request turns edge detection on afresh, glitch and all.
        drop_arming_glitch(self, Edge.NONE if rerequested else old, edge)

    def set_edge(self, edge: Edge) -> None:
        if self._direction is not Direction.INPUT:
            raise GPIOError(f"{self._description} must be an input to detect edges")
        self._apply(Direction.INPUT, self._pull, None, edge)
        self.read_events()  # drop anything queued before

    def fileno(self) -> int:
        if self._edge is Edge.NONE:
            raise GPIOError(f"{self._description} isn't detecting edges")
        return int(self._l().event_get_fd())

    def read_events(self) -> List[EdgeEvent]:
        if self._edge is Edge.NONE:
            return []
        line = self._l()
        rising = self._backend._gpiod.LineEvent.RISING_EDGE
        events: List[EdgeEvent] = []
        try:
            while line.event_wait(sec=0, nsec=0):
                e = line.event_read()
                events.append(EdgeEvent(rising=e.type == rising,
                                        timestamp_ns=e.sec * 1_000_000_000 + e.nsec))
        except OSError as e:
            raise translate_os_error(e, description=self._description, path=self._path) from e
        return events

    def get(self) -> int:
        try:
            return 1 if self._l().get_value() else 0
        except OSError as e:
            raise translate_os_error(e, description=self._description, path=self._path) from e

    def set(self, value: int) -> None:
        try:
            self._l().set_value(1 if value else 0)
        except OSError as e:
            raise translate_os_error(e, description=self._description, path=self._path) from e

    def release(self) -> None:
        line, self._line = self._line, None
        if line is not None:
            line.release()


class GpiodV1Backend(Backend):
    name = "gpiod-v1"

    def __init__(self, gpiod_module: Optional[ModuleType] = None, dev_dir: str = "/dev") -> None:
        self._gpiod: Any = gpiod_module or importlib.import_module("gpiod")
        self._dev_dir = dev_dir
        self._chips: Dict[str, Tuple[str, Any]] = {}
        self._labels: Dict[str, str] = {}  # path -> label, for error messages

    def _chip(self, label: str) -> Tuple[str, Any]:
        if label in self._chips:
            return self._chips[label]
        for path in list_chip_paths(self._dev_dir):
            if path in self._labels and self._labels[path] != label:
                continue
            try:
                chip = self._gpiod.Chip(path)
            except PermissionError as e:
                raise GPIOPermissionError(path) from e
            except OSError:
                continue
            found = chip.label()
            self._labels[path] = found
            if found == label:
                self._chips[label] = (path, chip)
                return path, chip
            chip.close()
        raise BackendUnavailableError(chip_not_found_message(label, sorted(self._labels.values())))

    def _request_args(
        self, direction: Direction, pull: Pull, value: Optional[int], edge: Edge = Edge.NONE
    ) -> Tuple[int, int, int]:
        g = self._gpiod
        if direction is Direction.OUTPUT:
            return g.LINE_REQ_DIR_OUT, 0, 1 if value else 0
        names = {
            Pull.OFF: "LINE_REQ_FLAG_BIAS_DISABLE",
            Pull.UP: "LINE_REQ_FLAG_BIAS_PULL_UP",
            Pull.DOWN: "LINE_REQ_FLAG_BIAS_PULL_DOWN",
        }
        flag = getattr(g, names[pull], None)
        if flag is None:
            if pull is Pull.OFF:
                flag = 0
            else:
                raise GPIOError(
                    f"pull-{pull.value} needs libgpiod 1.5 or newer; this system has an "
                    "older python3-libgpiod. Use an external resistor or upgrade."
                )
        if edge is Edge.NONE:
            return g.LINE_REQ_DIR_IN, flag, 0
        return {
            Edge.RISING: g.LINE_REQ_EV_RISING_EDGE,
            Edge.FALLING: g.LINE_REQ_EV_FALLING_EDGE,
            Edge.BOTH: g.LINE_REQ_EV_BOTH_EDGES,
        }[edge], flag, 0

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
        path, c = self._chip(chip)
        typ, flags, default = self._request_args(direction, pull, value)
        gline = c.get_line(line)
        try:
            gline.request(consumer=CONSUMER, type=typ, flags=flags, default_val=default)
        except OSError as e:
            consumer = None
            try:
                consumer = self.line_info(chip, line).consumer
            except Exception:
                pass
            raise translate_os_error(
                e, description=description, path=path, pull=pull, consumer=consumer
            ) from e
        return _Line(self, gline, path, description, direction, pull)

    def line_info(self, chip: str, line: int) -> LineInfo:
        _, c = self._chip(chip)
        gline = c.get_line(line)
        if hasattr(gline, "update"):
            try:
                gline.update()
            except OSError:
                pass
        g = self._gpiod
        d = gline.direction()
        if d == getattr(g.Line, "DIRECTION_INPUT", object()):
            direction: Optional[Direction] = Direction.INPUT
        elif d == getattr(g.Line, "DIRECTION_OUTPUT", object()):
            direction = Direction.OUTPUT
        else:
            direction = None
        return LineInfo(
            used=bool(gline.is_used()),
            consumer=gline.consumer() or None,
            direction=direction,
            name=gline.name() or None,
        )

    def close(self) -> None:
        for _, chip in self._chips.values():
            try:
                chip.close()
            except Exception:
                pass
        self._chips.clear()
        self._labels.clear()
