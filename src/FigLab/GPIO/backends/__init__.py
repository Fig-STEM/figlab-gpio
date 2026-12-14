"""Backend selection.

``auto`` (the default) and ``gpiod`` use the libgpiod Python bindings,
whichever API version is installed. ``simulation`` must be asked for by name.
"""

from __future__ import annotations

import importlib
import os
from types import ModuleType
from typing import Mapping, Optional

from ..boards import Board
from ..exceptions import BackendUnavailableError
from .base import Backend, Direction, Edge, EdgeEvent, LineHandle, LineInfo, Pull
from .simulation import SimulationBackend

BACKEND_ENV = "FIGLAB_GPIO_BACKEND"
BACKEND_NAMES = ("auto", "gpiod", "simulation")

_INSTALL_HINT = (
    "Install the libgpiod Python bindings: `pip install gpiod` (Python 3.10+, 64-bit "
    "Linux) or `sudo apt install python3-libgpiod`. To run without hardware, set "
    "FIGLAB_GPIO_BACKEND=simulation."
)


def gpiod_api_version(module: ModuleType) -> Optional[int]:
    """2 for libgpiod 2.x bindings, 1 for 1.x, None for anything else."""
    if hasattr(module, "LineSettings") and hasattr(module, "request_lines"):
        return 2
    if hasattr(module, "LINE_REQ_DIR_OUT") and hasattr(module, "Chip"):
        return 1
    return None


def hardware_backend(gpiod_module: Optional[ModuleType] = None) -> Backend:
    if gpiod_module is None:
        try:
            gpiod_module = importlib.import_module("gpiod")
        except ImportError as e:
            raise BackendUnavailableError(f"libgpiod isn't installed. {_INSTALL_HINT}") from e
    version = gpiod_api_version(gpiod_module)
    if version == 2:
        from .gpiod_v2 import GpiodV2Backend

        return GpiodV2Backend(gpiod_module)
    if version == 1:
        from .gpiod_v1 import GpiodV1Backend

        return GpiodV1Backend(gpiod_module)
    where = getattr(gpiod_module, "__file__", "?")
    raise BackendUnavailableError(
        f"The installed 'gpiod' module ({where}) is not the libgpiod binding FigLab.GPIO "
        f"knows. {_INSTALL_HINT}"
    )


def resolve_backend_name(name: Optional[str], env: Optional[Mapping[str, str]] = None) -> str:
    env = os.environ if env is None else env
    chosen = (name or env.get(BACKEND_ENV) or "auto").strip().lower()
    if chosen not in BACKEND_NAMES:
        raise ValueError(
            f"unknown backend {chosen!r}; choose one of {', '.join(BACKEND_NAMES)}"
        )
    return chosen


def create_backend(name: str, board: Board) -> Backend:
    if name == "simulation":
        return SimulationBackend(board)
    return hardware_backend()


__all__ = [
    "BACKEND_ENV",
    "BACKEND_NAMES",
    "Backend",
    "Direction",
    "Edge",
    "EdgeEvent",
    "LineHandle",
    "LineInfo",
    "Pull",
    "SimulationBackend",
    "create_backend",
    "gpiod_api_version",
    "hardware_backend",
    "resolve_backend_name",
]
