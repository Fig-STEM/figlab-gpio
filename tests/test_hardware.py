"""Tests on a real board. Skipped unless FIGLAB_GPIO_HARDWARE_TESTS=1.

Run on the board, as a user in the gpio group, with NOTHING connected to the
header except the optional jumper wires below:

    FIGLAB_GPIO_HARDWARE_TESTS=1 python -m pytest tests/test_hardware.py -v

Optional:
  FIGLAB_GPIO_EXPECT_BOARD=orange-pi-zero-2w   fail if detection says otherwise
  FIGLAB_GPIO_TEST_PINS=5,6,13,17              BCM pins for the input tests
                                               (default: commonly used pins)
  FIGLAB_GPIO_LOOPBACK=17:27,22:23             BCM pairs joined by a jumper wire
                                               (use a 1 kOhm resistor to be safe);
                                               the first drives, the second reads

See docs/hardware-testing.md for the full plan and what to record.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time

import pytest

import FigLab.GPIO as GPIO
from FigLab.GPIO._controller import Controller
from FigLab.GPIO.backends import Edge

pytestmark = [
    pytest.mark.hardware,
    pytest.mark.skipif(os.environ.get("FIGLAB_GPIO_HARDWARE_TESTS") != "1",
                       reason="set FIGLAB_GPIO_HARDWARE_TESTS=1 on a real board"),
]

COMMON_PINS = [5, 6, 10, 13, 17, 18, 22, 23, 24, 25, 27]


def _pins():
    raw = os.environ.get("FIGLAB_GPIO_TEST_PINS")
    return [int(p) for p in raw.split(",")] if raw else COMMON_PINS


def _loopback():
    raw = os.environ.get("FIGLAB_GPIO_LOOPBACK", "")
    pairs = []
    for item in filter(None, raw.split(",")):
        a, b = item.split(":")
        pairs.append((int(a), int(b)))
    return pairs


def _settles_to(channel, level, timeout=0.01):
    """Read until the input shows ``level``. A pin a pull resistor is charging
    takes some microseconds to cross the threshold (about 25 us measured on the
    Orange Pi 4 Pro with a jumper wire), so a read right after release can still
    show the old level."""
    deadline = time.monotonic() + timeout
    while GPIO.input(channel) != level:
        if time.monotonic() > deadline:
            return False
    return True


@pytest.fixture
def hw():
    GPIO._reset(Controller())
    GPIO.setwarnings(False)
    yield GPIO
    GPIO._state.warnings = False
    GPIO.cleanup()
    GPIO._reset()


def test_detects_expected_board(hw):
    info = GPIO.board_info()
    print(info)
    assert info["simulated"] is False
    assert info["backend"] in ("gpiod-v1", "gpiod-v2")
    expected = os.environ.get("FIGLAB_GPIO_EXPECT_BOARD")
    if expected:
        assert info["id"] == expected


def test_every_header_line_exists(hw):
    """Every BCM pin's chip is present and the line can be queried."""
    GPIO.setmode(GPIO.BCM)
    for bcm in range(28):
        info = GPIO.pin_info(bcm)
        print(bcm, info["soc_name"], info["chip"], info["line"], info["kernel"])


@pytest.mark.parametrize("bcm", _pins())
def test_input_pulls(hw, bcm):
    """With nothing connected, pull-up reads HIGH and pull-down reads LOW.

    Pins the board definition marks ``held_high`` must read HIGH with pull-down
    too: if one reads LOW, the board's table is wrong and should be fixed.
    """
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(bcm, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    assert GPIO.input(bcm) == GPIO.HIGH
    GPIO.setup(bcm, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    held_high = GPIO.pin_info(bcm)["held_high"]
    assert GPIO.input(bcm) == (GPIO.HIGH if held_high else GPIO.LOW), (
        "reads HIGH with pull-down: the board holds this pin high; mark it held_high"
        if not held_high else "marked held_high but reads LOW with pull-down")
    GPIO.cleanup(bcm)
    assert GPIO.pin_info(bcm)["kernel"]["used"] is False


@pytest.mark.parametrize("bcm", _pins())
def test_board_numbering_reaches_the_same_line(hw, bcm):
    GPIO.setmode(GPIO.BCM)
    physical = GPIO.pin_info(bcm)["physical"]
    GPIO.cleanup()
    GPIO.setmode(GPIO.BOARD)
    GPIO.setup(physical, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    assert GPIO.input(physical) == GPIO.HIGH
    assert GPIO.pin_info(physical)["bcm"] == bcm


@pytest.mark.parametrize("out_bcm, in_bcm", _loopback() or [pytest.param(0, 0, marks=pytest.mark.skip(
    reason="set FIGLAB_GPIO_LOOPBACK=OUT:IN with a jumper between the two pins"))])
def test_output_drives_a_wired_input(hw, out_bcm, in_bcm):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(in_bcm, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
    GPIO.setup(out_bcm, GPIO.OUT, initial=GPIO.LOW)
    for level in (GPIO.HIGH, GPIO.LOW, GPIO.HIGH, GPIO.LOW):
        GPIO.output(out_bcm, level)
        assert GPIO.input(in_bcm) == level
    # Pulls must not overpower a driven output.
    GPIO.setup(in_bcm, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    GPIO.output(out_bcm, GPIO.LOW)
    assert GPIO.input(in_bcm) == GPIO.LOW
    # After cleanup the output stops driving: the pull-up now wins.
    GPIO.cleanup(out_bcm)
    assert _settles_to(in_bcm, GPIO.HIGH)


def test_second_process_gets_a_clear_error(hw):
    bcm = _pins()[0]
    holder = subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(f"""
            import sys, FigLab.GPIO as GPIO
            GPIO.setmode(GPIO.BCM)
            GPIO.setup({bcm}, GPIO.IN)
            print("ready", flush=True)
            sys.stdin.read()
        """)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "ready"
        GPIO.setmode(GPIO.BCM)
        with pytest.raises(GPIO.ChannelInUseError, match="FigLab.GPIO"):
            GPIO.setup(bcm, GPIO.OUT)
    finally:
        holder.stdin.close()
        holder.wait(timeout=10)
    # Once the other process exits the line is free again.
    GPIO.setup(bcm, GPIO.IN)


# -- edge detection and PWM --------------------------------------------------------------------


def _wait_for(predicate, timeout=1.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not predicate():
        time.sleep(0.001)
    return predicate()


@pytest.mark.parametrize("bcm", _pins())
def test_every_pin_accepts_edge_detection(hw, bcm):
    """The kernel can give every pin an interrupt. (Whether edges arrive needs
    a wire: see the loopback tests and `python -m FigLab.GPIO walk inputs`.)"""
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(bcm, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    GPIO.add_event_detect(bcm, GPIO.BOTH)
    assert GPIO.pin_info(bcm)["edge_detection"] == "both"
    GPIO.remove_event_detect(bcm)


def _pairs():
    return _loopback() or [pytest.param(0, 0, marks=pytest.mark.skip(
        reason="set FIGLAB_GPIO_LOOPBACK=OUT:IN with a jumper between the two pins"))]


@pytest.mark.parametrize("out_bcm, in_bcm", _pairs())
def test_every_edge_through_a_wire_is_reported(hw, out_bcm, in_bcm):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(in_bcm, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
    GPIO.setup(out_bcm, GPIO.OUT, initial=GPIO.LOW)
    stamps = []
    GPIO.add_event_detect(in_bcm, GPIO.BOTH, callback=lambda ch: stamps.append(time.perf_counter()))
    sent = []
    for i in range(100):
        sent.append(time.perf_counter())
        GPIO.output(out_bcm, (i + 1) % 2)  # 50 rising, 50 falling
        time.sleep(0.002)
    assert _wait_for(lambda: len(stamps) >= 100)
    time.sleep(0.05)
    assert len(stamps) == 100
    latency_ms = sorted((r - s) * 1000 for s, r in zip(sent, stamps))
    print(f"callback latency: median {latency_ms[50]:.2f} ms, max {latency_ms[-1]:.2f} ms")
    assert latency_ms[50] < 20


@pytest.mark.parametrize("out_bcm, in_bcm", _pairs())
def test_edge_detection_survives_a_pull_change(hw, out_bcm, in_bcm):
    """Allwinner pins stop reporting edges when a watched line is reconfigured
    unless the backend re-arms the interrupt."""
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(in_bcm, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    GPIO.setup(out_bcm, GPIO.OUT, initial=GPIO.LOW)
    rises = []
    GPIO.add_event_detect(in_bcm, GPIO.RISING, callback=rises.append)
    GPIO.setup(in_bcm, GPIO.IN, pull_up_down=GPIO.PUD_OFF)  # reconfigure while watched
    for _ in range(5):
        GPIO.output(out_bcm, 1)
        time.sleep(0.002)
        GPIO.output(out_bcm, 0)
        time.sleep(0.002)
    assert _wait_for(lambda: len(rises) >= 5)
    time.sleep(0.05)
    assert len(rises) == 5


@pytest.mark.parametrize("out_bcm, in_bcm", _pairs())
def test_rising_only_and_bouncetime_through_a_wire(hw, out_bcm, in_bcm):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(in_bcm, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
    GPIO.setup(out_bcm, GPIO.OUT, initial=GPIO.LOW)
    rises = []
    GPIO.add_event_detect(in_bcm, GPIO.RISING, callback=rises.append)
    for _ in range(10):
        GPIO.output(out_bcm, 1)
        time.sleep(0.002)
        GPIO.output(out_bcm, 0)
        time.sleep(0.002)
    assert _wait_for(lambda: len(rises) >= 10)
    time.sleep(0.05)
    assert len(rises) == 10
    # A burst like a bouncing button: with a 100 ms bounce time only the first counts.
    GPIO.remove_event_detect(in_bcm)
    rises.clear()
    GPIO.add_event_detect(in_bcm, GPIO.RISING, callback=rises.append, bouncetime=100)
    for _ in range(10):  # 10 pulses of about 0.2 ms within 5 ms
        GPIO.output(out_bcm, 1)
        time.sleep(0.0002)
        GPIO.output(out_bcm, 0)
        time.sleep(0.0002)
    time.sleep(0.05)
    assert len(rises) == 1
    assert GPIO.event_detected(in_bcm) is True
    assert GPIO.event_detected(in_bcm) is False


@pytest.mark.parametrize("out_bcm, in_bcm", _pairs())
def test_wait_for_edge_through_a_wire(hw, out_bcm, in_bcm):
    import threading

    GPIO.setmode(GPIO.BCM)
    GPIO.setup(in_bcm, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
    GPIO.setup(out_bcm, GPIO.OUT, initial=GPIO.LOW)
    threading.Timer(0.05, GPIO.output, args=(out_bcm, GPIO.HIGH)).start()
    t0 = time.monotonic()
    assert GPIO.wait_for_edge(in_bcm, GPIO.RISING, timeout=2000) == in_bcm
    assert time.monotonic() - t0 < 1
    assert GPIO.wait_for_edge(in_bcm, GPIO.RISING, timeout=100) is None


@pytest.mark.parametrize("out_bcm, in_bcm", _pairs())
@pytest.mark.parametrize("freq, duty", [(50, 7.5), (50, 25), (100, 50), (500, 75)])
def test_pwm_through_a_wire(hw, out_bcm, in_bcm, freq, duty):
    """Measure the PWM on the wired input with edge timestamps (from the
    kernel, via the event backend), so Python's own timing doesn't count."""
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(in_bcm, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
    GPIO.setup(out_bcm, GPIO.OUT, initial=GPIO.LOW)
    handle = GPIO._state._channels[GPIO.pin_info(in_bcm)["physical"]].handle
    handle.set_edge(Edge.BOTH)
    p = GPIO.PWM(out_bcm, freq)
    p.start(duty)
    time.sleep(0.2)
    handle.read_events()  # discard the start-up
    events = []
    end = time.monotonic() + 1.0
    while time.monotonic() < end:  # read often: the kernel queues only so many events
        time.sleep(0.02)
        events += handle.read_events()
    p.stop()
    handle.set_edge(Edge.NONE)
    rises = [e.timestamp_ns for e in events if e.rising]
    assert len(rises) > freq * 0.8, f"only {len(rises)} rising edges in 1 s"
    periods = [(b - a) / 1e6 for a, b in zip(rises, rises[1:])]
    highs = []
    for a, b in zip(events, events[1:]):
        if a.rising and not b.rising:
            highs.append((b.timestamp_ns - a.timestamp_ns) / 1e6)
    periods.sort()
    highs.sort()
    target = 1000 / freq
    med_period, med_high = periods[len(periods) // 2], highs[len(highs) // 2]
    print(f"PWM {freq} Hz {duty}%: period median {med_period:.3f} ms "
          f"(min {periods[0]:.3f}, max {periods[-1]:.3f}); high median {med_high:.3f} ms "
          f"(min {highs[0]:.3f}, max {highs[-1]:.3f}); target {target:.3f} / "
          f"{target * duty / 100:.3f} ms")
    assert abs(med_period - target) < target * 0.05
    assert abs(med_high - target * duty / 100) < max(0.15, target * duty / 100 * 0.1)


@pytest.mark.parametrize("out_bcm, in_bcm", _pairs())
@pytest.mark.parametrize("busy", ["python", "input"])
def test_pwm_keeps_time_while_the_program_is_busy(hw, out_bcm, in_bcm, busy):
    """A servo pulse must stay right while the program is busy (a loop, or
    polling an input as an ultrasonic sensor does). A thread in the program
    would wait for Python's global lock: 1.5 ms pulses came out 5-50 ms."""
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(in_bcm, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
    GPIO.setup(out_bcm, GPIO.OUT, initial=GPIO.LOW)
    handle = GPIO._state._channels[GPIO.pin_info(in_bcm)["physical"]].handle
    handle.set_edge(Edge.BOTH)
    p = GPIO.PWM(out_bcm, 50)
    p.start(7.5)
    time.sleep(0.2)
    handle.read_events()
    end = time.monotonic() + 1.0  # 50 pulses: 100 events fit the kernel's queue
    x = 0
    while time.monotonic() < end:
        if busy == "python":
            x += 1
        else:
            GPIO.input(in_bcm)
    events = handle.read_events()
    p.stop()
    handle.set_edge(Edge.NONE)
    highs = [(b.timestamp_ns - a.timestamp_ns) / 1e6
             for a, b in zip(events, events[1:]) if a.rising and not b.rising]
    off = [round(h, 3) for h in highs if abs(h - 1.5) > 0.3]
    print(f"busy {busy}: {len(highs)} pulses, {min(highs):.3f}-{max(highs):.3f} ms, "
          f"{len(off)} off by more than 0.3 ms")
    assert len(highs) >= 40
    assert len(off) <= 1, off
