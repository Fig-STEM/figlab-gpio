"""Guided walk tests: check every header pin of a real board with one wire.

``python -m FigLab.GPIO walk inputs``
    Every GPIO pin is an input with pull-up. The person touches a grounded
    wire to the pin it asks for; it must be that pin, and only that pin, that
    reads LOW. This checks the whole input map one pin at a time, which a
    jumper between two pins can't (it passes even if their lines are swapped).
    Every pin also watches for falling edges, so each touch checks that the
    pin's edge detection (its interrupt) works too.

``python -m FigLab.GPIO walk outputs``
    One pin at a time blinks; the person moves an LED lead to the pin it names
    and answers whether the LED blinks. This checks every output.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set

from . import _constants as C
from ._controller import Controller
from .boards import HeaderPin, PinKind
from .exceptions import ChannelInUseError, GPIOError

Out = Callable[[str], None]


def _pins_of(ctl: Controller) -> List[HeaderPin]:
    return sorted(ctl.board().gpio_pins(), key=lambda p: p.physical)


def _kind_pins(ctl: Controller, *kinds: PinKind) -> str:
    return ", ".join(str(p.physical) for p in ctl.board().pins if p.kind in kinds)


def _name(pin: HeaderPin) -> str:
    return f"pin {pin.physical} (BCM {pin.bcm}, {pin.soc_name})"


def _write_report(path: Optional[str], report: Dict[str, Any]) -> None:
    if path:
        with open(path, "w") as f:
            json.dump(report, f, indent=2)
            f.write("\n")


def walk_inputs(
    ctl: Controller,
    *,
    out: Out = print,
    sleep: Callable[[float], None] = time.sleep,
    poll: float = 0.01,
    settle_polls: int = 5,
    tries: int = 3,
    report: Optional[str] = None,
) -> int:
    board = ctl.board()
    pins = _pins_of(ctl)
    out(f"Input walk on {board.name}: {len(pins)} pins.")
    out(f"Wire a jumper to a GND pin ({_kind_pins(ctl, PinKind.GROUND)}), ideally through a "
        "1 kOhm resistor, and touch its free end to each pin when asked.")
    out(f"Never touch the 3.3V/5V pins ({_kind_pins(ctl, PinKind.POWER_3V3, PinKind.POWER_5V)}) "
        "with it: without the resistor that shorts the power supply.")
    out("Ctrl+C stops early.\n")

    ctl.warnings = False
    ctl.setmode(C.BOARD)
    results: Dict[int, Dict[str, Any]] = {}
    usable: List[HeaderPin] = []
    try:
        for pin in pins:
            try:
                ctl.setup(pin.physical, C.IN, pull_up_down=C.PUD_UP)
                usable.append(pin)
            except ChannelInUseError as e:
                results[pin.physical] = {"result": "skipped", "detail": str(e)}

        no_edges: Dict[int, str] = {}
        for pin in usable:
            try:
                ctl.add_event_detect(pin.physical, C.FALLING)
            except GPIOError as e:
                no_edges[pin.physical] = str(e)

        def edge_seen(physical: int) -> bool:
            # Edges are reported by a background thread: give it a moment
            # (real time, whatever `sleep` is).
            deadline = time.monotonic() + 0.25
            while not ctl.event_detected(physical):
                if time.monotonic() > deadline:
                    return False
                time.sleep(0.002)
            return True

        def low_pins() -> Set[int]:
            return {p.physical for p in usable if ctl.input(p.physical) == C.LOW}

        def settled() -> Set[int]:
            # The same set of LOW pins on several polls in a row, so a wire
            # sliding across the header or bouncing doesn't count.
            last: Optional[Set[int]] = None
            same = 0
            while True:
                now = low_pins()
                same = same + 1 if now == last else 0
                last = now
                if same >= settle_polls:
                    return now
                sleep(poll)

        stuck = settled()
        if stuck:
            names = ", ".join(str(p) for p in sorted(stuck))
            out(f"These pins read LOW with nothing touching them: {names}. "
                "Disconnect everything from the header (except the GND wire) and run again.")
            return 1

        for pin in usable:
            if pin.physical not in no_edges:
                ctl.event_detected(pin.physical)  # forget edges from setting up
        for i, pin in enumerate(usable, 1):
            seen: List[List[int]] = []
            ok = False
            edge = False
            for attempt in range(tries):
                again = " again" if attempt else ""
                out(f"[{i}/{len(usable)}] Touch {_name(pin)}{again}")
                while not (low := settled()):
                    sleep(poll)
                seen.append(sorted(low))
                if low == {pin.physical}:
                    ok = True
                    edge = pin.physical not in no_edges and edge_seen(pin.physical)
                    out("    OK" if edge else "    reads LOW, but edge detection saw nothing")
                else:
                    got = ", ".join(str(p) for p in sorted(low))
                    out(f"    WRONG: expected pin {pin.physical}, but pin(s) {got} read LOW")
                while settled():  # wait for the wire to come off
                    sleep(poll)
                if ok:
                    break
            results[pin.physical] = {
                "result": ("ok" if edge else "no-edge") if ok else "wrong",
                "edge_detection": "ok" if edge else no_edges.get(pin.physical, "no edge seen"),
                "bcm": pin.bcm,
                "soc_name": pin.soc_name,
                "read_low": seen,
            }
    except KeyboardInterrupt:
        out("\nStopped.")
    finally:
        ctl.cleanup()
    return _summary(board.name, "inputs", pins, results, out, report)


def walk_outputs(
    ctl: Controller,
    *,
    out: Out = print,
    ask: Callable[[str], str] = input,
    blink: float = 0.2,
    report: Optional[str] = None,
) -> int:
    board = ctl.board()
    pins = _pins_of(ctl)
    out(f"Output walk on {board.name}: {len(pins)} pins.")
    out("Wire an LED: short leg to a GND pin "
        f"({_kind_pins(ctl, PinKind.GROUND)}), long leg through a 330 Ohm resistor to a "
        "loose jumper. Hold the jumper on the pin named; that pin blinks.")
    out("Answer y (blinks), d (blinks but dim), n (doesn't blink) or q (stop).\n")

    ctl.warnings = False
    ctl.setmode(C.BOARD)
    results: Dict[int, Dict[str, Any]] = {}
    answers = {"y": "ok", "d": "dim", "n": "no-light"}
    try:
        for i, pin in enumerate(pins, 1):
            try:
                ctl.setup(pin.physical, C.OUT, initial=C.LOW)
            except ChannelInUseError as e:
                results[pin.physical] = {"result": "skipped", "detail": str(e)}
                out(f"[{i}/{len(pins)}] {_name(pin)}: skipped, {e}")
                continue
            stop = threading.Event()

            def blinker(physical: int = pin.physical) -> None:
                level = C.HIGH
                while True:  # at least one HIGH, however fast the answer comes
                    ctl.output(physical, level)
                    level = C.LOW if level == C.HIGH else C.HIGH
                    if stop.wait(blink):
                        break

            t = threading.Thread(target=blinker, daemon=True)
            t.start()
            try:
                while True:
                    a = ask(f"[{i}/{len(pins)}] LED on {_name(pin)}: blinking? [y/d/n/q] ")
                    a = a.strip().lower()[:1]  # no default: Enter alone asks again
                    if a in answers or a == "q":
                        break
            finally:
                stop.set()
                t.join()
                ctl.cleanup(pin.physical)
            if a == "q":
                out("Stopped.")
                break
            results[pin.physical] = {"result": answers[a], "bcm": pin.bcm,
                                     "soc_name": pin.soc_name}
    except (KeyboardInterrupt, EOFError):
        out("\nStopped.")
    finally:
        ctl.cleanup()
    return _summary(board.name, "outputs", pins, results, out, report)


def _summary(board_name: str, kind: str, pins: List[HeaderPin],
             results: Dict[int, Dict[str, Any]], out: Out, report: Optional[str]) -> int:
    for pin in pins:
        results.setdefault(pin.physical, {"result": "not tested", "bcm": pin.bcm,
                                          "soc_name": pin.soc_name})
    by: Dict[str, List[int]] = {}
    for physical, r in sorted(results.items()):
        by.setdefault(r["result"], []).append(physical)
    ok = len(by.get("ok", []))
    out(f"\n{kind[:-1].capitalize()} walk on {board_name}: {ok}/{len(pins)} OK")
    for result, physicals in by.items():
        if result != "ok":
            out(f"  {result}: pins {', '.join(map(str, physicals))}")
    _write_report(report, {"board": board_name, "walk": kind,
                           "pins": {str(k): v for k, v in sorted(results.items())}})
    if report:
        out(f"Report written to {report}")
    return 0 if ok == len(pins) else 1
