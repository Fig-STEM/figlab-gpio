"""Helpers shared by the libgpiod backends."""

from __future__ import annotations

import errno
import re
from pathlib import Path
from typing import List, Optional

from ..exceptions import ChannelInUseError, GPIOError, GPIOPermissionError
from .base import Pull

_CHIP_RE = re.compile(r"gpiochip(\d+)$")


def list_chip_paths(dev_dir: str = "/dev") -> List[str]:
    """``/dev/gpiochip*`` sorted by number."""
    found = []
    for p in Path(dev_dir).glob("gpiochip*"):
        m = _CHIP_RE.match(p.name)
        if m:
            found.append((int(m.group(1)), str(p)))
    return [path for _, path in sorted(found)]


def chip_not_found_message(label: str, available: List[str]) -> str:
    have = ", ".join(available) if available else "no GPIO chips"
    return (
        f"GPIO chip '{label}' was not found (this kernel has: {have}). The board was "
        "detected but its kernel exposes different GPIO controllers than FigLab.GPIO "
        "expects; please report this with the output of `gpiodetect`."
    )


def translate_os_error(
    e: OSError,
    *,
    description: str,
    path: str,
    pull: Optional[Pull] = None,
    consumer: Optional[str] = None,
) -> Exception:
    if e.errno == errno.EBUSY:
        return ChannelInUseError(description, consumer)
    if e.errno in (errno.EACCES, errno.EPERM):
        return GPIOPermissionError(path)
    if pull is not None and pull is not Pull.OFF and e.errno in (
        errno.EINVAL,
        errno.EOPNOTSUPP,
        errno.ENOTSUP,
    ):
        return GPIOError(
            f"{description}: the GPIO driver rejected pull-{pull.value} ({e.strerror}). "
            "Pull-up/down needs Linux 5.5+; use an external resistor otherwise."
        )
    return GPIOError(f"{description}: {e.strerror or e} (errno {e.errno})")
