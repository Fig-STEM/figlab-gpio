"""Backend for the libgpiod 2.x Python bindings (``gpiod`` 2.x).

Used with ``pip install gpiod`` and with Debian trixie / Raspberry Pi OS trixie
``python3-libgpiod``. Each line is its own request, so lines can be set up and
released one at a time.
"""

from __future__ import annotations

import importlib
import os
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


EVENT_BUFFER_SIZE = 256


class _Line(LineHandle):
    def __init__(self, backend: "GpiodV2Backend", request: Any, offset: int, path: str,
                 description: str, direction: Direction, pull: Pull) -> None:
        self._backend = backend
        self._req: Optional[Any] = request
        self._offset = offset
        self._path = path
        self._description = description
        self._direction = direction
        self._pull = pull
        self._edge = Edge.NONE

    def _request(self) -> Any:
        if self._req is None:
            raise GPIOError(f"{self._description} has been released")
        return self._req

    def reconfigure(self, direction: Direction, pull: Pull, value: Optional[int]) -> None:
        edge = self._edge if direction is Direction.INPUT else Edge.NONE
        if edge is not Edge.NONE:
            # Reconfiguring a line makes the kernel set it to "GPIO input"
            # again, but it only re-requests the interrupt when the edge
            # setting changes. On Allwinner SoCs the interrupt is a separate
            # pin function, so the pin would stop reporting edges (seen on the
            # Orange Pi 4 Pro). Turning edges off and on again re-arms it;
            # an edge in between is missed.
            self._apply(direction, pull, value, Edge.NONE)
        self._apply(direction, pull, value, edge)

    def _apply(self, direction: Direction, pull: Pull, value: Optional[int], edge: Edge) -> None:
        settings = self._backend._settings(direction, pull, value, edge)
        try:
            self._request().reconfigure_lines({self._offset: settings})
        except OSError as e:
            raise translate_os_error(
                e, description=self._description, path=self._path, pull=pull
            ) from e
        old, self._edge = self._edge, edge
        self._direction, self._pull = direction, pull
        drop_arming_glitch(self, old, edge)

    def set_edge(self, edge: Edge) -> None:
        if self._direction is not Direction.INPUT:
            raise GPIOError(f"{self._description} must be an input to detect edges")
        self._apply(Direction.INPUT, self._pull, None, edge)
        self.read_events()  # drop anything queued before

    def fileno(self) -> int:
        return int(self._request().fd)

    def read_events(self) -> List[EdgeEvent]:
        req = self._request()
        rising = self._backend._gpiod.EdgeEvent.Type.RISING_EDGE
        events: List[EdgeEvent] = []
        try:
            while req.wait_edge_events(0):
                events.extend(
                    EdgeEvent(rising=e.event_type == rising, timestamp_ns=e.timestamp_ns)
                    for e in req.read_edge_events()
                )
        except OSError as e:
            raise translate_os_error(e, description=self._description, path=self._path) from e
        return events

    def get(self) -> int:
        try:
            v = self._request().get_value(self._offset)
        except OSError as e:
            raise translate_os_error(e, description=self._description, path=self._path) from e
        return 1 if v == self._backend._gpiod.line.Value.ACTIVE else 0

    def pwm_target(self) -> Optional[Tuple[int, str]]:
        # The request holds this one line, as line 0 of the request. Only for a
        # real kernel line request (not a test double).
        fd = int(self._request().fd)
        try:
            if os.readlink(f"/proc/self/fd/{fd}") != "anon_inode:gpio-line":
                return None
        except OSError:
            return None
        return fd, "gpio-v2"

    def set(self, value: int) -> None:
        Value = self._backend._gpiod.line.Value
        try:
            self._request().set_value(self._offset, Value.ACTIVE if value else Value.INACTIVE)
        except OSError as e:
            raise translate_os_error(e, description=self._description, path=self._path) from e

    def release(self) -> None:
        req, self._req = self._req, None
        if req is not None:
            req.release()


class GpiodV2Backend(Backend):
    name = "gpiod-v2"

    def __init__(self, gpiod_module: Optional[ModuleType] = None, dev_dir: str = "/dev") -> None:
        self._gpiod: Any = gpiod_module or importlib.import_module("gpiod")
        self._dev_dir = dev_dir
        self._paths: Dict[str, str] = {}

    def _chip_path(self, label: str) -> str:
        if label in self._paths:
            return self._paths[label]
        g = self._gpiod
        for path in list_chip_paths(self._dev_dir):
            if path in self._paths.values():
                continue  # already scanned, and its label isn't `label`
            try:
                if not g.is_gpiochip_device(path):
                    continue
                with g.Chip(path) as chip:
                    found = chip.get_info().label
            except PermissionError as e:
                raise GPIOPermissionError(path) from e
            except OSError:
                continue
            self._paths.setdefault(found, path)
            if found == label:
                return path
        raise BackendUnavailableError(chip_not_found_message(label, sorted(self._paths)))

    def _settings(self, direction: Direction, pull: Pull, value: Optional[int],
                  edge: Edge = Edge.NONE) -> Any:
        line = self._gpiod.line
        if direction is Direction.OUTPUT:
            return self._gpiod.LineSettings(
                direction=line.Direction.OUTPUT,
                output_value=line.Value.ACTIVE if value else line.Value.INACTIVE,
            )
        bias = {
            Pull.OFF: line.Bias.DISABLED,
            Pull.UP: line.Bias.PULL_UP,
            Pull.DOWN: line.Bias.PULL_DOWN,
        }[pull]
        if edge is Edge.NONE:
            return self._gpiod.LineSettings(direction=line.Direction.INPUT, bias=bias)
        edge_detection = {
            Edge.RISING: line.Edge.RISING,
            Edge.FALLING: line.Edge.FALLING,
            Edge.BOTH: line.Edge.BOTH,
        }[edge]
        return self._gpiod.LineSettings(
            direction=line.Direction.INPUT, bias=bias, edge_detection=edge_detection
        )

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
        path = self._chip_path(chip)
        settings = self._settings(direction, pull, value)
        try:
            # A bigger edge-event queue than the kernel's default (16), so a
            # slow callback doesn't lose edges.
            request = self._gpiod.request_lines(
                path, consumer=CONSUMER, config={line: settings},
                event_buffer_size=EVENT_BUFFER_SIZE,
            )
        except OSError as e:
            consumer = None
            try:
                consumer = self.line_info(chip, line).consumer
            except Exception:
                pass
            raise translate_os_error(
                e, description=description, path=path, pull=pull, consumer=consumer
            ) from e
        return _Line(self, request, line, path, description, direction, pull)

    def line_info(self, chip: str, line: int) -> LineInfo:
        path = self._chip_path(chip)
        g = self._gpiod
        try:
            with g.Chip(path) as c:
                info = c.get_line_info(line)
        except OSError as e:
            raise translate_os_error(e, description=f"{chip} line {line}", path=path) from e
        if info.direction == g.line.Direction.INPUT:
            direction: Optional[Direction] = Direction.INPUT
        elif info.direction == g.line.Direction.OUTPUT:
            direction = Direction.OUTPUT
        else:
            direction = None
        return LineInfo(
            used=bool(info.used),
            consumer=info.consumer or None,
            direction=direction,
            name=info.name or None,
        )
