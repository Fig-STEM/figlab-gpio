"""Board detection from the device tree.

Detection only reads files; it never touches GPIO lines. A board matches when
its board-specific ``compatible`` string (the first one in its definition) is
in ``/proc/device-tree/compatible``. SoC-level strings alone never match, since
two boards with the same SoC can wire their headers differently.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Tuple

from .boards import BOARDS, Board, board_ids, get_board
from .exceptions import UnsupportedBoardError

BOARD_ENV = "FIGLAB_GPIO_BOARD"

_DT_DIRS = ("proc/device-tree", "sys/firmware/devicetree/base")


@dataclass(frozen=True)
class DeviceTreeInfo:
    model: Optional[str]
    compatibles: Tuple[str, ...]


def _read(path: Path) -> Optional[bytes]:
    try:
        return path.read_bytes()
    except OSError:
        return None


def read_device_tree(root: str = "/") -> DeviceTreeInfo:
    """Read the device-tree model and compatible strings under ``root``."""
    for rel in _DT_DIRS:
        base = Path(root, rel)
        compat = _read(base / "compatible")
        if compat is None:
            continue
        model = _read(base / "model")
        compatibles = tuple(s.decode("utf-8", "replace") for s in compat.split(b"\0") if s)
        model_str = model.rstrip(b"\0").decode("utf-8", "replace") if model else None
        return DeviceTreeInfo(model=model_str, compatibles=compatibles)
    return DeviceTreeInfo(model=None, compatibles=())


def match_board(info: DeviceTreeInfo) -> Optional[Board]:
    for board in BOARDS:
        if board.compatibles[0] in info.compatibles:
            return board
    return None


def detect_board(
    root: str = "/",
    env: Optional[Mapping[str, str]] = None,
) -> Board:
    """Return the board this program runs on.

    ``FIGLAB_GPIO_BOARD`` (a board id) overrides detection. Raises
    :class:`UnsupportedBoardError` when nothing matches; it never guesses.
    """
    env = os.environ if env is None else env
    override = env.get(BOARD_ENV)
    if override:
        try:
            return get_board(override.strip())
        except KeyError as e:
            raise UnsupportedBoardError(
                model=f"{BOARD_ENV}={override}", compatibles=(), supported=board_ids()
            ) from e
    info = read_device_tree(root)
    board = match_board(info)
    if board is None:
        raise UnsupportedBoardError(info.model, info.compatibles, board_ids())
    return board
