"""Command line: ``python -m FigLab.GPIO {info,pins,boards,check,walk}``.

Only ``walk`` changes pins (it is an interactive hardware test, see ``_walk``).
``check`` only reads line information.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from . import __version__
from ._controller import Controller
from .boards import BOARDS, Board, PinKind
from .exceptions import GPIOError, GPIOPermissionError


def _pin_label(board: Board, physical: int) -> str:
    pin = board.by_physical(physical)
    assert pin is not None
    if pin.kind is not PinKind.GPIO:
        return pin.kind.value
    return f"BCM {pin.bcm:<2} {pin.soc_name}"


def format_pin_table(board: Board) -> str:
    """Header drawn as two columns, like the physical connector."""
    rows = [f"{board.name} ({board.soc}), 40-pin header", ""]
    rows.append(f"{'function':>18} {'name':>16} {'pin':>4} | {'pin':<4} {'name':<16} function")
    for odd in range(1, 41, 2):
        left, right = board.by_physical(odd), board.by_physical(odd + 1)
        assert left is not None and right is not None
        lf = ", ".join(left.functions)
        rf = ", ".join(right.functions)
        rows.append(
            f"{lf[:18]:>18} {_pin_label(board, odd):>16} {odd:>4} | "
            f"{odd + 1:<4} {_pin_label(board, odd + 1):<16} {rf}"
        )
    chips = ", ".join(board.chips)
    rows += ["", f"GPIO chips: {chips}", f"Verification: {board.verification.value}"]
    return "\n".join(rows)


def _cmd_boards(args: argparse.Namespace) -> int:
    if args.json:
        print(json.dumps([{"id": b.id, "name": b.name, "soc": b.soc,
                           "verification": b.verification.value} for b in BOARDS], indent=2))
        return 0
    for b in BOARDS:
        print(f"{b.id:<24} {b.name:<26} {b.soc:<18} {b.verification.value}")
    return 0


def _cmd_info(ctl: Controller, args: argparse.Namespace) -> int:
    info = ctl.board_info()
    if args.json:
        print(json.dumps(info, indent=2))
    else:
        for k, v in info.items():
            if isinstance(v, list):
                v = "; ".join(v) if v else "-"
            print(f"{k:>14}: {v}")
    return 0


def _cmd_pins(ctl: Controller, args: argparse.Namespace) -> int:
    board = ctl.board()
    if args.json:
        print(json.dumps([
            {"physical": p.physical, "kind": p.kind.value, "bcm": p.bcm, "chip": p.chip,
             "line": p.line, "soc_name": p.soc_name, "functions": list(p.functions),
             "notes": p.notes, "held_high": p.held_high}
            for p in board.pins
        ], indent=2))
    else:
        print(format_pin_table(board))
    return 0


def _cmd_check(ctl: Controller, args: argparse.Namespace) -> int:
    board = ctl.board()
    backend = ctl.backend()
    print(f"{board.name}, backend {backend.name}")
    problems = 0
    for pin in sorted(board.gpio_pins(), key=lambda p: p.bcm or 0):
        assert pin.chip is not None and pin.line is not None
        try:
            info = backend.line_info(pin.chip, pin.line)
        except GPIOPermissionError as e:
            print(f"ERROR {e}")  # the same for every pin, so say it once
            return 1
        except GPIOError as e:
            print(f"BCM {pin.bcm:>2} pin {pin.physical:>2}: ERROR {e}")
            problems += 1
            continue
        state = f"used by {info.consumer or '?'}" if info.used else "free"
        direction = info.direction.value if info.direction else "?"
        name = f", kernel name {info.name}" if info.name else ""
        mismatch = ""
        if pin.line_name and info.name and info.name.startswith("GPIO") \
                and info.name != pin.line_name:
            mismatch = f"  <-- expected {pin.line_name}"
            problems += 1
        print(f"BCM {pin.bcm:>2} pin {pin.physical:>2} {pin.soc_name:>6} "
              f"{pin.chip}:{pin.line:<4} {state}, {direction}{name}{mismatch}")
    return 1 if problems else 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m FigLab.GPIO",
                                     description="FigLab.GPIO board and pin information")
    parser.add_argument("--version", action="version", version=f"FigLab.GPIO {__version__}")
    parser.add_argument("--board", help="board id instead of detecting (see `boards`)")
    parser.add_argument("--backend", help="auto, gpiod or simulation")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--report", metavar="FILE", help="walk: also save the results as JSON")
    parser.add_argument("command", nargs="?", default="info",
                        choices=["info", "pins", "boards", "check", "walk"])
    parser.add_argument("what", nargs="?", choices=["inputs", "outputs"],
                        help="walk: test every pin as an input (GND wire) or output (LED)")
    args = parser.parse_args(argv)
    if args.command == "walk" and args.what is None:
        parser.error("walk needs 'inputs' or 'outputs'")
    if args.command == "boards":
        return _cmd_boards(args)
    ctl = Controller()
    try:
        ctl.configure(board=args.board, backend=args.backend)
        if args.command == "info":
            return _cmd_info(ctl, args)
        if args.command == "pins":
            return _cmd_pins(ctl, args)
        if args.command == "walk":
            from . import _walk

            if args.what == "inputs":
                return _walk.walk_inputs(ctl, report=args.report)
            return _walk.walk_outputs(ctl, report=args.report)
        return _cmd_check(ctl, args)
    except (GPIOError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
