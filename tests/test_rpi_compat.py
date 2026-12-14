"""Code written for RPi.GPIO must work after changing only the import line.

The expectations below come from RPi.GPIO 0.7.1's C source (source/py_gpio.c and
source/py_pwm.c): the keyword names its functions accept, and the exception type and
message it raises for each mistake. Existing programs catch these
(`except RuntimeError`) and show the messages, so they must not drift.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable, List

import pytest

import FigLab.GPIO as GPIO

# kwlist of each RPi.GPIO function that takes keywords. Functions parsed with
# PyArg_ParseTuple (input, output, setmode, ...) take no keywords at all.
RPI_KEYWORDS = {
    "setup": ["channel", "direction", "pull_up_down", "initial"],
    "cleanup": ["channel"],
    "add_event_detect": ["gpio", "edge", "callback", "bouncetime"],
    "add_event_callback": ["gpio", "callback"],
    "wait_for_edge": ["channel", "edge", "bouncetime", "timeout"],
}


@pytest.mark.parametrize("name", sorted(RPI_KEYWORDS))
def test_keyword_names_match_rpi_gpio(name: str) -> None:
    params = list(inspect.signature(getattr(GPIO, name)).parameters)
    assert params[: len(RPI_KEYWORDS[name])] == RPI_KEYWORDS[name]


def test_keywords_work_as_in_rpi_gpio(sim: Any) -> None:
    sim.setmode(sim.BCM)
    sim.setup(channel=17, direction=sim.IN, pull_up_down=sim.PUD_UP)
    sim.add_event_detect(gpio=17, edge=sim.FALLING, callback=None, bouncetime=50)
    sim.add_event_callback(gpio=17, callback=lambda channel: None)
    sim.remove_event_detect(17)
    assert sim.wait_for_edge(channel=17, edge=sim.RISING, bouncetime=5, timeout=10) is None
    sim.cleanup(channel=17)


def _bcm(*steps: Callable[[], Any]) -> Callable[[], Any]:
    def run() -> None:
        GPIO.setmode(GPIO.BCM)
        for step in steps:
            step()
    return run


def _pwm_twice() -> None:
    GPIO.setup(18, GPIO.OUT)
    first = GPIO.PWM(18, 50)
    try:
        GPIO.PWM(18, 50)
    finally:
        first.stop()


S = GPIO.setup
MISTAKES: List[Any] = [
    ("no setmode", lambda: S(17, GPIO.OUT), RuntimeError,
     "Please set pin numbering mode using GPIO.setmode(GPIO.BOARD) or GPIO.setmode(GPIO.BCM)"),
    ("second mode", _bcm(lambda: GPIO.setmode(GPIO.BOARD)), ValueError,
     "A different mode has already been set!"),
    ("bad mode", lambda: GPIO.setmode(5), ValueError, "An invalid mode was passed to setmode()"),
    ("pin not on header", _bcm(lambda: S(99, GPIO.OUT)), ValueError, "The channel sent is invalid"),
    ("channel is a string", _bcm(lambda: S("17", GPIO.OUT)), ValueError,
     "Channel must be an integer"),
    ("bad direction", _bcm(lambda: S(17, 5)), ValueError,
     "An invalid direction was passed to setup()"),
    ("pull on output", _bcm(lambda: S(17, GPIO.OUT, pull_up_down=GPIO.PUD_UP)), ValueError,
     "pull_up_down parameter is not valid for outputs"),
    ("initial on input", _bcm(lambda: S(17, GPIO.IN, initial=GPIO.HIGH)), ValueError,
     "initial parameter is not valid for inputs"),
    ("bad pull", _bcm(lambda: S(17, GPIO.IN, pull_up_down=7)), ValueError,
     "Invalid value for pull_up_down - should be either PUD_OFF, PUD_UP or PUD_DOWN"),
    ("input before setup", _bcm(lambda: GPIO.input(17)), RuntimeError,
     "You must setup() the GPIO channel first"),
    ("output before setup", _bcm(lambda: GPIO.output(17, 1)), RuntimeError,
     "You must setup() the GPIO channel first"),
    ("output on an input", _bcm(lambda: S(17, GPIO.IN), lambda: GPIO.output(17, 1)),
     RuntimeError, "The GPIO channel has not been set up as an OUTPUT"),
    ("value count", _bcm(lambda: S([17, 27], GPIO.OUT), lambda: GPIO.output([17, 27], [1, 0, 1])),
     RuntimeError, "Number of channels != number of values"),
    ("events on an output", _bcm(lambda: S(17, GPIO.OUT), lambda: GPIO.add_event_detect(17, GPIO.RISING)),
     RuntimeError, "You must setup() the GPIO channel as an input first"),
    ("bad edge", _bcm(lambda: S(17, GPIO.IN), lambda: GPIO.add_event_detect(17, 5)), ValueError,
     "The edge must be set to RISING, FALLING or BOTH"),
    ("bouncetime 0", _bcm(lambda: S(17, GPIO.IN),
                          lambda: GPIO.add_event_detect(17, GPIO.RISING, bouncetime=0)),
     ValueError, "Bouncetime must be greater than 0"),
    ("callback not callable", _bcm(lambda: S(17, GPIO.IN),
                                   lambda: GPIO.add_event_detect(17, GPIO.RISING, callback=5)),
     TypeError, "Parameter must be callable"),
    ("events twice", _bcm(lambda: S(17, GPIO.IN), lambda: GPIO.add_event_detect(17, GPIO.RISING),
                          lambda: GPIO.add_event_detect(17, GPIO.FALLING)),
     RuntimeError, "Conflicting edge detection already enabled for this GPIO channel"),
    ("callback before detect", _bcm(lambda: S(17, GPIO.IN), lambda: GPIO.add_event_callback(17, print)),
     RuntimeError, "Add event detection using add_event_detect first before adding a callback"),
    ("wait timeout 0", _bcm(lambda: S(17, GPIO.IN), lambda: GPIO.wait_for_edge(17, GPIO.RISING, timeout=0)),
     ValueError, "Timeout must be greater than 0"),
    ("wait while watched", _bcm(lambda: S(17, GPIO.IN), lambda: GPIO.add_event_detect(17, GPIO.RISING),
                                lambda: GPIO.wait_for_edge(17, GPIO.RISING, timeout=10)),
     RuntimeError, "Conflicting edge detection events already exist for this GPIO channel"),
    ("PWM before setup", _bcm(lambda: GPIO.PWM(18, 50)), RuntimeError,
     "You must setup() the GPIO channel as an output first"),
    ("PWM frequency 0", _bcm(lambda: S(18, GPIO.OUT), lambda: GPIO.PWM(18, 0)), ValueError,
     "frequency must be greater than 0.0"),
    ("PWM twice", _bcm(_pwm_twice), RuntimeError, "A PWM object already exists for this GPIO channel"),
    ("duty over 100", _bcm(lambda: S(18, GPIO.OUT), lambda: GPIO.PWM(18, 50).start(101)), ValueError,
     "dutycycle must have a value from 0.0 to 100.0"),
]


@pytest.mark.parametrize("case", MISTAKES, ids=[m[0] for m in MISTAKES])
def test_mistakes_raise_what_rpi_gpio_raises(sim: Any, case: Any) -> None:
    _, run, kind, message = case
    with pytest.raises(kind) as raised:
        run()
    assert str(raised.value).startswith(message)


def test_cleanup_with_nothing_set_up_only_warns(sim: Any) -> None:
    with pytest.warns(RuntimeWarning, match="No channels have been set up yet"):
        sim.cleanup()
