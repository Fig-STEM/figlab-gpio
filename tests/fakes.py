"""Stand-ins for the libgpiod Python bindings (1.x and 2.x APIs).

They model only what FigLab.GPIO uses, plus the kernel behaviour that matters
(busy lines, permissions, labels). Tests built on them check our logic, not
the hardware: see tests/test_hardware.py for that.
"""

from __future__ import annotations

import enum
import errno
import socket
import time
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple


@dataclass
class FakeLine:
    name: Optional[str] = None
    used: bool = False
    consumer: Optional[str] = None
    direction: str = "input"
    bias: str = "as-is"
    value: int = 0
    external: Optional[int] = None  # level something outside drives on an input
    edge: str = "none"  # none / rising / falling / both
    events: List[Tuple[bool, int]] = field(default_factory=list)  # (rising, ns)
    _wake: Optional[Tuple[socket.socket, socket.socket]] = None

    def level(self) -> int:
        if self.direction == "output":
            return self.value
        if self.external is not None:
            return self.external
        return {"pull-up": 1}.get(self.bias, 0)

    def fd(self) -> int:
        if self._wake is None:
            r, w = socket.socketpair()
            r.setblocking(False)
            self._wake = (r, w)
        return self._wake[0].fileno()

    def queue(self, rising: bool) -> None:
        self.events.append((rising, time.monotonic_ns()))
        self.fd()
        assert self._wake is not None
        self._wake[1].send(b"!")

    def drive(self, value: Optional[int]) -> None:
        """Something outside drives the pin; queues an edge event if watched."""
        before = self.level()
        self.external = value
        after = self.level()
        if after != before and self.direction == "input" and (
                self.edge == "both" or self.edge == ("rising" if after else "falling")):
            self.events.append((after == 1, time.monotonic_ns()))
            self.fd()
            assert self._wake is not None
            self._wake[1].send(b"!")

    def pop_events(self) -> List[Tuple[bool, int]]:
        events, self.events = self.events, []
        if self._wake is not None:
            try:
                while self._wake[0].recv(4096):
                    pass
            except BlockingIOError:
                pass
        return events


@dataclass
class FakeKernel:
    """GPIO chips as the kernel would expose them, keyed by /dev path."""

    dev_dir: Path
    chips: Dict[str, Tuple[str, Dict[int, FakeLine]]] = field(default_factory=dict)
    no_permission: Set[str] = field(default_factory=set)
    calls: List[tuple] = field(default_factory=list)
    #: Report a rising edge when edge detection is turned on while a line is
    #: HIGH, as the Orange Pi 4 Pro's kernel does.
    arming_glitch: bool = False

    def add_chip(self, label: str, num_lines: int, names: Optional[Dict[int, str]] = None) -> str:
        path = str(self.dev_dir / f"gpiochip{len(self.chips)}")
        Path(path).write_text("")
        lines = {i: FakeLine(name=(names or {}).get(i)) for i in range(num_lines)}
        self.chips[path] = (label, lines)
        return path

    def line(self, label: str, offset: int) -> FakeLine:
        for lbl, lines in self.chips.values():
            if lbl == label:
                return lines[offset]
        raise KeyError(label)

    def open(self, path: str) -> Tuple[str, Dict[int, FakeLine]]:
        if path in self.no_permission:
            raise PermissionError(errno.EACCES, "Permission denied", path)
        if path not in self.chips:
            raise FileNotFoundError(errno.ENOENT, "No such file", path)
        return self.chips[path]


# -- libgpiod 2.x ---------------------------------------------------------------


class Direction(enum.Enum):
    AS_IS = 1
    INPUT = 2
    OUTPUT = 3


class Bias(enum.Enum):
    AS_IS = 1
    UNKNOWN = 2
    DISABLED = 3
    PULL_UP = 4
    PULL_DOWN = 5


class Value(enum.Enum):
    INACTIVE = 0
    ACTIVE = 1


class Edge(enum.Enum):
    NONE = 1
    RISING = 2
    FALLING = 3
    BOTH = 4


_EDGE_NAMES = {Edge.NONE: "none", Edge.RISING: "rising", Edge.FALLING: "falling",
               Edge.BOTH: "both"}


_BIAS_NAMES = {Bias.DISABLED: "disabled", Bias.PULL_UP: "pull-up", Bias.PULL_DOWN: "pull-down",
               Bias.AS_IS: None}


def make_gpiod_v2(kernel: FakeKernel) -> types.ModuleType:
    @dataclass
    class LineSettings:
        direction: Direction = Direction.AS_IS
        edge_detection: Edge = Edge.NONE
        bias: Bias = Bias.AS_IS
        output_value: Value = Value.INACTIVE

    class EdgeEvent:
        class Type(enum.Enum):
            RISING_EDGE = 1
            FALLING_EDGE = 2

        def __init__(self, rising: bool, ns: int, offset: int) -> None:
            self.event_type = self.Type.RISING_EDGE if rising else self.Type.FALLING_EDGE
            self.timestamp_ns = ns
            self.line_offset = offset

    @dataclass
    class ChipInfo:
        name: str
        label: str
        num_lines: int

    @dataclass
    class LineInfo:
        offset: int
        name: str
        used: bool
        consumer: str
        direction: Direction

    def apply(fl: FakeLine, s: LineSettings) -> None:
        if s.direction == Direction.OUTPUT:
            fl.direction = "output"
            fl.value = s.output_value.value
        elif s.direction == Direction.INPUT:
            fl.direction = "input"
        if _BIAS_NAMES.get(s.bias):
            fl.bias = _BIAS_NAMES[s.bias]  # type: ignore[assignment]
        if s.edge_detection != Edge.NONE and s.direction != Direction.INPUT:
            raise ValueError("edge detection needs an input")  # as libgpiod does
        was = fl.edge
        fl.edge = _EDGE_NAMES[s.edge_detection]
        if kernel.arming_glitch and was == "none" and fl.edge in ("rising", "both") \
                and fl.level() == 1:
            fl.queue(rising=True)

    class LineRequest:
        def __init__(self, lines: Dict[int, FakeLine], offsets: List[int]) -> None:
            self._lines = lines
            self.offsets = offsets
            self.released = False

        def _check(self, offset: int) -> FakeLine:
            if self.released:
                raise RuntimeError("request released")
            if offset not in self.offsets:
                raise ValueError(offset)
            return self._lines[offset]

        def get_value(self, offset: int) -> Value:
            kernel.calls.append(("get_value", offset))
            return Value(self._check(offset).level())

        def set_value(self, offset: int, value: Value) -> None:
            kernel.calls.append(("set_value", offset, value))
            fl = self._check(offset)
            if fl.direction != "output":
                raise OSError(errno.EPERM, "not an output")
            fl.value = value.value

        def reconfigure_lines(self, config: Dict[int, LineSettings]) -> None:
            kernel.calls.append(("reconfigure_lines", dict(config)))
            for offset, s in config.items():
                apply(self._check(offset), s)

        @property
        def fd(self) -> int:
            assert len(self.offsets) == 1  # FigLab.GPIO requests one line at a time
            return self._check(self.offsets[0]).fd()

        def wait_edge_events(self, timeout: float = 0) -> bool:
            return any(self._check(o).events for o in self.offsets)

        def read_edge_events(self, max_events: Optional[int] = None) -> list:
            out = []
            for o in self.offsets:
                out += [EdgeEvent(r, ns, o) for r, ns in self._check(o).pop_events()]
            return out

        def release(self) -> None:
            kernel.calls.append(("release", tuple(self.offsets)))
            for o in self.offsets:
                self._lines[o].used = False
                self._lines[o].consumer = None
                self._lines[o].edge = "none"
            self.released = True

    class Chip:
        def __init__(self, path: str) -> None:
            self.path = path
            self._label, self._lines = kernel.open(path)

        def __enter__(self) -> "Chip":
            return self

        def __exit__(self, *exc: object) -> None:
            self.close()

        def close(self) -> None:
            pass

        def get_info(self) -> ChipInfo:
            return ChipInfo(Path(self.path).name, self._label, len(self._lines))

        def get_line_info(self, offset: int) -> LineInfo:
            fl = self._lines[offset]
            d = Direction.OUTPUT if fl.direction == "output" else Direction.INPUT
            return LineInfo(offset, fl.name or "", fl.used, fl.consumer or "", d)

        def request_lines(self, config: Dict[int, LineSettings], consumer: Optional[str] = None,
                          **_: object) -> LineRequest:
            kernel.calls.append(("request_lines", self.path, dict(config), consumer))
            for offset in config:
                if self._lines[offset].used:
                    raise OSError(errno.EBUSY, "Device or resource busy")
            for offset, s in config.items():
                fl = self._lines[offset]
                fl.used, fl.consumer = True, consumer
                apply(fl, s)
            return LineRequest(self._lines, list(config))

    def request_lines(path: str, **kwargs: object) -> LineRequest:
        with Chip(path) as chip:
            return chip.request_lines(**kwargs)  # type: ignore[arg-type]

    def is_gpiochip_device(path: str) -> bool:
        return path in kernel.chips

    mod = types.ModuleType("gpiod")
    mod.__version__ = "2.fake"  # type: ignore[attr-defined]
    mod.Chip = Chip  # type: ignore[attr-defined]
    mod.LineSettings = LineSettings  # type: ignore[attr-defined]
    mod.EdgeEvent = EdgeEvent  # type: ignore[attr-defined]
    mod.request_lines = request_lines  # type: ignore[attr-defined]
    mod.is_gpiochip_device = is_gpiochip_device  # type: ignore[attr-defined]
    mod.line = types.SimpleNamespace(  # type: ignore[attr-defined]
        Direction=Direction, Bias=Bias, Value=Value, Edge=Edge)
    return mod


# -- libgpiod 1.x ---------------------------------------------------------------

# Values from libgpiod 1.6's Python bindings.
LINE_REQ_DIR_AS_IS, LINE_REQ_DIR_IN, LINE_REQ_DIR_OUT = 1, 2, 3
LINE_REQ_EV_FALLING_EDGE, LINE_REQ_EV_RISING_EDGE, LINE_REQ_EV_BOTH_EDGES = 4, 5, 6
_EV_TYPES = {LINE_REQ_EV_FALLING_EDGE: "falling", LINE_REQ_EV_RISING_EDGE: "rising",
             LINE_REQ_EV_BOTH_EDGES: "both"}
FLAG_BIAS_DISABLE, FLAG_BIAS_PULL_DOWN, FLAG_BIAS_PULL_UP = 8, 16, 32


def make_gpiod_v1(kernel: FakeKernel, with_bias: bool = True,
                  with_set_config: bool = True) -> types.ModuleType:
    flag_bias = {FLAG_BIAS_DISABLE: "disabled", FLAG_BIAS_PULL_DOWN: "pull-down",
                 FLAG_BIAS_PULL_UP: "pull-up"}

    class Line:
        DIRECTION_INPUT = 1
        DIRECTION_OUTPUT = 2

        def __init__(self, fl: FakeLine, offset: int) -> None:
            self._fl = fl
            self._offset = offset
            self._requested = False

        def _apply(self, type: int, flags: int, value: int) -> None:
            was = self._fl.edge
            self._fl.edge = _EV_TYPES.get(type, "none")
            if kernel.arming_glitch and was == "none" and self._fl.edge in ("rising", "both") \
                    and self._fl.level() == 1:
                self._fl.queue(rising=True)
            if type == LINE_REQ_DIR_OUT:
                self._fl.direction, self._fl.value = "output", value
            elif type == LINE_REQ_DIR_IN or type in _EV_TYPES:
                self._fl.direction = "input"
            for bit, name in flag_bias.items():
                if flags & bit:
                    self._fl.bias = name

        def request(self, consumer: str, type: int, flags: int = 0, default_val: int = 0) -> None:
            kernel.calls.append(("request", self._offset, consumer, type, flags, default_val))
            if self._fl.used:
                raise OSError(errno.EBUSY, "Device or resource busy")
            self._fl.used, self._fl.consumer = True, consumer
            self._requested = True
            self._apply(type, flags, default_val)

        def set_config(self, direction: int, flags: int, value: int = 0) -> None:
            kernel.calls.append(("set_config", self._offset, direction, flags, value))
            if self._fl.edge != "none" or direction in _EV_TYPES:
                raise OSError(errno.EINVAL, "Invalid argument")  # as the kernel does
            self._apply(direction, flags, value)

        def event_get_fd(self) -> int:
            if self._fl.edge == "none":
                raise OSError(errno.EPERM, "line not requested for events")
            return self._fl.fd()

        def event_wait(self, sec: int = 0, nsec: int = 0) -> bool:
            return bool(self._fl.events)

        def event_read(self) -> "LineEvent":
            rising, ns = self._fl.events[0]
            self._fl.events = self._fl.events[1:]
            if not self._fl.events:
                self._fl.pop_events()  # empty the wake-up socket
            return LineEvent(LineEvent.RISING_EDGE if rising else LineEvent.FALLING_EDGE,
                             ns // 1_000_000_000, ns % 1_000_000_000)

        def get_value(self) -> int:
            return self._fl.level()

        def set_value(self, value: int) -> None:
            kernel.calls.append(("set_value", self._offset, value))
            self._fl.value = value

        def release(self) -> None:
            kernel.calls.append(("release", self._offset))
            if self._requested:
                self._fl.used, self._fl.consumer = False, None
                self._fl.edge = "none"
                self._requested = False

        def is_used(self) -> bool:
            return self._fl.used

        def consumer(self) -> Optional[str]:
            return self._fl.consumer

        def direction(self) -> int:
            return self.DIRECTION_OUTPUT if self._fl.direction == "output" else self.DIRECTION_INPUT

        def name(self) -> Optional[str]:
            return self._fl.name

        def update(self) -> None:
            pass

    if not with_set_config:
        del Line.set_config

    class LineEvent:
        RISING_EDGE = 1
        FALLING_EDGE = 2

        def __init__(self, type: int, sec: int, nsec: int) -> None:
            self.type, self.sec, self.nsec = type, sec, nsec

    class Chip:
        def __init__(self, path: str) -> None:
            self._label, self._lines = kernel.open(path)
            self._objs: Dict[int, Line] = {}
            self.closed = False

        def label(self) -> str:
            return self._label

        def get_line(self, offset: int) -> Line:
            if offset not in self._objs:
                self._objs[offset] = Line(self._lines[offset], offset)
            return self._objs[offset]

        def close(self) -> None:
            self.closed = True

    mod = types.ModuleType("gpiod")
    mod.Chip = Chip  # type: ignore[attr-defined]
    mod.Line = Line  # type: ignore[attr-defined]
    mod.LINE_REQ_DIR_AS_IS = LINE_REQ_DIR_AS_IS  # type: ignore[attr-defined]
    mod.LINE_REQ_DIR_IN = LINE_REQ_DIR_IN  # type: ignore[attr-defined]
    mod.LINE_REQ_DIR_OUT = LINE_REQ_DIR_OUT  # type: ignore[attr-defined]
    mod.LINE_REQ_EV_FALLING_EDGE = LINE_REQ_EV_FALLING_EDGE  # type: ignore[attr-defined]
    mod.LINE_REQ_EV_RISING_EDGE = LINE_REQ_EV_RISING_EDGE  # type: ignore[attr-defined]
    mod.LINE_REQ_EV_BOTH_EDGES = LINE_REQ_EV_BOTH_EDGES  # type: ignore[attr-defined]
    mod.LineEvent = LineEvent  # type: ignore[attr-defined]
    if with_bias:
        mod.LINE_REQ_FLAG_BIAS_DISABLE = FLAG_BIAS_DISABLE  # type: ignore[attr-defined]
        mod.LINE_REQ_FLAG_BIAS_PULL_DOWN = FLAG_BIAS_PULL_DOWN  # type: ignore[attr-defined]
        mod.LINE_REQ_FLAG_BIAS_PULL_UP = FLAG_BIAS_PULL_UP  # type: ignore[attr-defined]
    return mod


def write_device_tree(root: Path, compatibles: List[str], model: Optional[str] = None,
                      subdir: str = "proc/device-tree") -> Path:
    dt = root / subdir
    dt.mkdir(parents=True, exist_ok=True)
    (dt / "compatible").write_bytes(b"".join(c.encode() + b"\0" for c in compatibles))
    if model is not None:
        (dt / "model").write_bytes(model.encode() + b"\0")
    return root
