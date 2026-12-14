"""Board definitions: which chip line sits behind each header pin.

To add a board, write a :class:`Board` in a module here (see
``CONTRIBUTING.md``), add it to :data:`BOARDS`, and add its raw vendor table
to the cross-check test.
"""

from __future__ import annotations

from typing import Dict, Tuple

from . import orange_pi, raspberry_pi
from ._types import Board, HeaderPin, PinKind, Verification
from .header import BCM_TO_PHYSICAL, PHYSICAL_TO_BCM

BOARDS: Tuple[Board, ...] = raspberry_pi.BOARDS + orange_pi.BOARDS

_BY_ID: Dict[str, Board] = {b.id: b for b in BOARDS}
assert len(_BY_ID) == len(BOARDS), "duplicate board id"


def get_board(board_id: str) -> Board:
    """Look up a board by id (e.g. ``"orange-pi-zero-2w"``)."""
    try:
        return _BY_ID[board_id]
    except KeyError:
        known = ", ".join(sorted(_BY_ID))
        raise KeyError(f"unknown board {board_id!r}; known boards: {known}") from None


def board_ids() -> Tuple[str, ...]:
    return tuple(_BY_ID)


__all__ = [
    "BCM_TO_PHYSICAL",
    "BOARDS",
    "Board",
    "HeaderPin",
    "PHYSICAL_TO_BCM",
    "PinKind",
    "Verification",
    "board_ids",
    "get_board",
]
