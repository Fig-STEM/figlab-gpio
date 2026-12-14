from __future__ import annotations

import sys
from pathlib import Path
from typing import Iterator

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import FigLab.GPIO as GPIO  # noqa: E402
from FigLab.GPIO._controller import Controller  # noqa: E402

from fakes import FakeKernel  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FIGLAB_GPIO_BOARD", raising=False)
    monkeypatch.delenv("FIGLAB_GPIO_BACKEND", raising=False)


@pytest.fixture
def gpio(tmp_path: Path) -> Iterator[object]:
    """The public module with fresh state, no device tree, nothing configured."""
    GPIO._reset(Controller(root=str(tmp_path / "root"), env={}))
    yield GPIO
    try:
        GPIO._state.warnings = False
        GPIO._state.cleanup()
    except Exception:
        pass
    GPIO._reset()


@pytest.fixture(params=["raspberry-pi-4-b", "raspberry-pi-5", "orange-pi-zero-2w",
                        "orange-pi-4-pro"])
def sim(request: pytest.FixtureRequest, gpio: object) -> object:
    """The public module simulating one board of each kind."""
    GPIO.configure(board=request.param, backend="simulation")
    GPIO.setwarnings(True)
    return GPIO


@pytest.fixture
def kernel(tmp_path: Path) -> FakeKernel:
    dev = tmp_path / "dev"
    dev.mkdir()
    return FakeKernel(dev_dir=dev)
