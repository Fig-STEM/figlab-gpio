"""Event detection and software PWM, on the simulator (every board type).

Timing assertions are loose on purpose: these run on busy CI machines. The
hardware tests measure real timing on a board.
"""

from __future__ import annotations

import gc
import threading
import time

import pytest

import FigLab.GPIO as GPIO

BUTTON = 27  # BCM, pin 13
LED = 17  # BCM, pin 11


def wait_until(predicate, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


def press(sim, bcm=BUTTON, times=1, gap=0.02):
    """A clean press and release (pull-up wiring: pressed = LOW)."""
    for _ in range(times):
        sim.set_input(bcm, 0)
        time.sleep(gap)
        sim.set_input(bcm, None)
        time.sleep(gap)


def event_threads():
    return [t for t in threading.enumerate() if t.name == "FigLab.GPIO events" and t.is_alive()]


@pytest.fixture
def button(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(BUTTON, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    return GPIO.simulator()


# -- add_event_detect ----------------------------------------------------------------------


@pytest.mark.parametrize("edge, expected", [(GPIO.FALLING, 2), (GPIO.RISING, 2), (GPIO.BOTH, 4)])
def test_callback_per_edge(button, edge, expected):
    calls = []
    GPIO.add_event_detect(BUTTON, edge, callback=calls.append)
    press(button, times=2)
    assert wait_until(lambda: len(calls) == expected), calls
    time.sleep(0.05)
    assert calls == [BUTTON] * expected


def test_callback_gets_the_channel_in_board_numbering(sim):
    GPIO.setmode(GPIO.BOARD)
    GPIO.setup(13, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    calls = []
    GPIO.add_event_detect(13, GPIO.FALLING, callback=calls.append)
    press(GPIO.simulator())
    assert wait_until(lambda: calls == [13])


def test_event_detected_is_true_once(button):
    GPIO.add_event_detect(BUTTON, GPIO.FALLING)
    assert GPIO.event_detected(BUTTON) is False
    press(button)
    assert wait_until(lambda: GPIO._state._watches[13].detected)
    assert GPIO.event_detected(BUTTON) is True
    assert GPIO.event_detected(BUTTON) is False


def test_event_detected_without_detection_is_false(button):
    assert GPIO.event_detected(BUTTON) is False


def test_bouncetime_ignores_quick_edges(button):
    calls = []
    GPIO.add_event_detect(BUTTON, GPIO.FALLING, callback=calls.append, bouncetime=300)
    press(button, times=3, gap=0.01)  # three presses within ~60 ms: one counts
    time.sleep(0.1)
    assert calls == [BUTTON]
    time.sleep(0.3)
    press(button)  # after the bounce time it counts again
    assert wait_until(lambda: len(calls) == 2)


def test_extra_callbacks_run_in_order(button):
    order = []
    GPIO.add_event_detect(BUTTON, GPIO.FALLING, callback=lambda ch: order.append(("a", ch)))
    GPIO.add_event_callback(BUTTON, lambda ch: order.append(("b", ch)))
    press(button)
    assert wait_until(lambda: order == [("a", BUTTON), ("b", BUTTON)])


def test_remove_event_detect(button):
    calls = []
    GPIO.add_event_detect(BUTTON, GPIO.FALLING, callback=calls.append)
    GPIO.remove_event_detect(BUTTON)
    press(button)
    time.sleep(0.05)
    assert calls == []
    assert button.state(BUTTON)["edge"] == "none"
    GPIO.add_event_detect(BUTTON, GPIO.FALLING, callback=calls.append)  # allowed again
    press(button)
    assert wait_until(lambda: calls == [BUTTON])
    GPIO.remove_event_detect(LED)  # never watched: nothing happens


def test_a_failing_callback_doesnt_stop_the_others(button, capsys):
    calls = []

    def broken(ch):
        raise ZeroDivisionError("oops")

    GPIO.add_event_detect(BUTTON, GPIO.FALLING, callback=broken)
    GPIO.add_event_callback(BUTTON, calls.append)
    press(button, times=2)
    assert wait_until(lambda: len(calls) == 2)
    assert "ZeroDivisionError: oops" in capsys.readouterr().err


def test_callbacks_may_use_gpio_and_clean_up(button):
    GPIO.setup(LED, GPIO.OUT, initial=GPIO.LOW)
    done = threading.Event()

    def toggle_then_stop(ch):
        GPIO.output(LED, not GPIO.input(LED))
        GPIO.remove_event_detect(ch)
        done.set()

    GPIO.add_event_detect(BUTTON, GPIO.FALLING, callback=toggle_then_stop)
    press(button, times=2)
    assert done.wait(2)
    time.sleep(0.05)
    assert button.level(LED) == 1  # toggled once: the second press wasn't watched


def test_cleanup_from_a_callback(button):
    done = threading.Event()

    def stop_everything(ch):
        GPIO.cleanup()
        done.set()

    GPIO.add_event_detect(BUTTON, GPIO.FALLING, callback=stop_everything)
    press(button)
    assert done.wait(2)
    assert wait_until(lambda: not event_threads())
    assert GPIO.getmode() is None


def test_event_detect_errors(button):
    with pytest.raises(ValueError, match="RISING, FALLING or BOTH"):
        GPIO.add_event_detect(BUTTON, GPIO.HIGH)
    with pytest.raises(ValueError, match="Bouncetime must be greater than 0"):
        GPIO.add_event_detect(BUTTON, GPIO.RISING, bouncetime=0)
    with pytest.raises(TypeError, match="callable"):
        GPIO.add_event_detect(BUTTON, GPIO.RISING, callback=42)
    with pytest.raises(RuntimeError, match="as an input first"):
        GPIO.add_event_detect(LED, GPIO.RISING)  # not set up
    GPIO.setup(LED, GPIO.OUT)
    with pytest.raises(RuntimeError, match="as an input first"):
        GPIO.add_event_detect(LED, GPIO.RISING)  # an output
    with pytest.raises(RuntimeError, match="add_event_detect first"):
        GPIO.add_event_callback(BUTTON, print)
    GPIO.add_event_detect(BUTTON, GPIO.RISING)
    with pytest.raises(RuntimeError, match="Conflicting edge detection already enabled"):
        GPIO.add_event_detect(BUTTON, GPIO.FALLING)
    with pytest.raises(TypeError, match="callable"):
        GPIO.add_event_callback(BUTTON, "print")
    # RPi.GPIO's "no bounce time" sentinel is accepted
    GPIO.remove_event_detect(BUTTON)
    GPIO.add_event_detect(BUTTON, GPIO.RISING, bouncetime=-666)


def test_setup_output_stops_detection_and_input_keeps_it(button):
    calls = []
    GPIO.add_event_detect(BUTTON, GPIO.FALLING, callback=calls.append)
    GPIO.setup(BUTTON, GPIO.IN, pull_up_down=GPIO.PUD_UP)  # same direction: kept
    press(button)
    assert wait_until(lambda: calls == [BUTTON])
    GPIO.setup(BUTTON, GPIO.OUT)
    assert GPIO.pin_info(BUTTON)["edge_detection"] is None
    GPIO.setup(BUTTON, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    press(button)
    time.sleep(0.05)
    assert calls == [BUTTON]


def test_cleanup_stops_the_event_thread(button):
    GPIO.add_event_detect(BUTTON, GPIO.FALLING)
    assert event_threads()
    GPIO.cleanup(BUTTON)  # one channel: detection off, thread may stay
    assert GPIO.pin_info(BUTTON, )["set_up"] is False
    GPIO.setup(BUTTON, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    GPIO.add_event_detect(BUTTON, GPIO.FALLING)
    GPIO.cleanup()
    assert wait_until(lambda: not event_threads())


def test_pin_info_shows_edge_detection(button):
    assert GPIO.pin_info(BUTTON)["edge_detection"] is None
    GPIO.add_event_detect(BUTTON, GPIO.BOTH)
    assert GPIO.pin_info(BUTTON)["edge_detection"] == "both"


# -- wait_for_edge --------------------------------------------------------------------------


def test_wait_for_edge_returns_the_channel(button):
    threading.Timer(0.05, press, args=(button,)).start()
    t0 = time.monotonic()
    assert GPIO.wait_for_edge(BUTTON, GPIO.FALLING, timeout=2000) == BUTTON
    assert time.monotonic() - t0 < 1.5
    assert button.state(BUTTON)["edge"] == "none"  # detection is off again


def test_wait_for_edge_times_out(button):
    t0 = time.monotonic()
    assert GPIO.wait_for_edge(BUTTON, GPIO.RISING, timeout=100) is None
    assert 0.09 < time.monotonic() - t0 < 1.0


def test_wait_for_edge_ignores_the_other_edge(button):
    def release_then_press():
        button.set_input(BUTTON, 0)
        time.sleep(0.03)
        button.set_input(BUTTON, None)  # rising: ignored by a FALLING wait

    button.set_input(BUTTON, None)
    threading.Timer(0.05, release_then_press).start()
    assert GPIO.wait_for_edge(BUTTON, GPIO.RISING, timeout=2000) == BUTTON


def test_wait_for_edge_doesnt_block_other_threads(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(BUTTON, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    GPIO.setup(LED, GPIO.OUT, initial=GPIO.LOW)
    GPIO.simulator().connect(LED, BUTTON)  # a jumper from the LED pin to the button pin
    # Another thread uses GPIO while this one waits: it would hang if the
    # wait held the library's lock.
    threading.Timer(0.05, GPIO.output, args=(LED, GPIO.HIGH)).start()
    assert GPIO.wait_for_edge(BUTTON, GPIO.RISING, timeout=2000) == BUTTON


def test_wait_for_edge_errors(button):
    with pytest.raises(ValueError, match="Timeout must be greater than 0"):
        GPIO.wait_for_edge(BUTTON, GPIO.RISING, timeout=0)
    with pytest.raises(RuntimeError, match="as an input first"):
        GPIO.wait_for_edge(LED, GPIO.RISING, timeout=10)
    GPIO.add_event_detect(BUTTON, GPIO.RISING)
    with pytest.raises(RuntimeError, match="Conflicting edge detection events already exist"):
        GPIO.wait_for_edge(BUTTON, GPIO.RISING, timeout=10)


def test_wait_for_edge_returns_when_cleaned_up_meanwhile(button):
    threading.Timer(0.05, GPIO.cleanup, args=(BUTTON,)).start()
    t0 = time.monotonic()
    assert GPIO.wait_for_edge(BUTTON, GPIO.RISING) is None
    assert time.monotonic() - t0 < 2


# -- PWM ------------------------------------------------------------------------------------


@pytest.fixture
def led(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(LED, GPIO.OUT, initial=GPIO.LOW)
    return GPIO.simulator()


def measure(sim, bcm, seconds):
    """Duty cycle (%) and frequency (Hz) from the simulator's timestamped writes."""
    since = time.monotonic_ns()
    time.sleep(seconds)
    writes = [(e.t, e.detail["value"]) for e in sim.events_for(bcm) if e.t >= since]
    rises = [t for t, v in writes if v == 1]
    if len(rises) < 3:
        return None, len(rises) / seconds
    start, end = rises[0], rises[-1]
    high = 0
    for (t, v), (t_next, _) in zip(writes, writes[1:]):
        if v == 1 and start <= t < end:
            high += min(t_next, end) - t
    return 100.0 * high / (end - start), (len(rises) - 1) / ((end - start) / 1e9)


def test_pwm_duty_cycle_and_frequency(led):
    p = GPIO.PWM(LED, 50)
    p.start(25)
    duty, freq = measure(led, LED, 0.5)
    p.stop()
    assert 15 < duty < 35, duty
    assert 35 < freq < 60, freq
    assert led.level(LED) == 0  # stop() leaves it LOW


def test_pwm_changes_take_effect(led):
    p = GPIO.PWM(LED, 50)
    p.start(20)
    time.sleep(0.05)
    p.ChangeDutyCycle(80)
    p.ChangeFrequency(100)
    time.sleep(0.05)
    duty, freq = measure(led, LED, 0.5)
    p.stop()
    assert 70 < duty < 90, duty
    assert 70 < freq < 115, freq
    assert (p.duty_cycle, p.frequency) == (80, 100)


@pytest.mark.parametrize("dc, level", [(0, 0), (100, 1)])
def test_pwm_at_0_and_100_percent_is_steady(led, dc, level):
    p = GPIO.PWM(LED, 200)
    p.start(dc)
    time.sleep(0.1)
    writes = {e.detail["value"] for e in led.events_for(LED)}
    p.stop()
    assert writes == {level}


@pytest.mark.parametrize("how", ["stop", "cleanup", "del"])
def test_stopping_never_cuts_a_pulse_short(led, how):
    """A servo keeps the last pulse it got, so stop() in the middle of a pulse
    must finish it: every pulse has its full width (seen on an Orange Pi 4 Pro
    as a servo sometimes ending at the wrong angle)."""
    import random

    sim = led
    for _ in range(8):
        GPIO.setup(LED, GPIO.OUT, initial=GPIO.LOW)
        since = time.monotonic_ns()
        p = GPIO.PWM(LED, 50)
        p.start(25)  # 5 ms pulses every 20 ms: stops land inside one a quarter of the time
        time.sleep(0.03 + random.random() * 0.02)
        if how == "stop":
            p.stop()
        elif how == "cleanup":
            GPIO.cleanup(LED)
        del p
        if how == "del":
            gc.collect()
        writes = [(e.t, e.detail["value"]) for e in sim.events_for(LED, "set") if e.t >= since]
        assert writes and writes[-1][1] == 0
        highs = [(t2 - t1) / 1e6 for (t1, v1), (t2, _) in zip(writes, writes[1:]) if v1 == 1]
        assert highs and min(highs) > 4.9, highs  # never short (CI can stretch one)


def test_pwm_restart_after_stop(led):
    p = GPIO.PWM(LED, 100)
    p.start(50)
    p.stop()
    assert not p.running
    p.start(50)
    assert p.running
    duty, _ = measure(led, LED, 0.2)
    p.stop()
    assert 35 < duty < 65


def test_pwm_errors(led):
    with pytest.raises(ValueError, match="frequency must be greater than 0.0"):
        GPIO.PWM(LED, 0)
    p = GPIO.PWM(LED, 50)
    with pytest.raises(RuntimeError, match="A PWM object already exists"):
        GPIO.PWM(LED, 50)
    for bad in (-1, 100.5, "x"):
        with pytest.raises(ValueError, match="dutycycle must have a value from 0.0 to 100.0"):
            p.start(bad)
        with pytest.raises(ValueError, match="dutycycle"):
            p.ChangeDutyCycle(bad)
    with pytest.raises(ValueError, match="frequency"):
        p.ChangeFrequency(-5)
    with pytest.raises(RuntimeError, match="as an output first"):
        GPIO.PWM(BUTTON, 50)  # not set up
    GPIO.setup(BUTTON, GPIO.IN)
    with pytest.raises(RuntimeError, match="as an output first"):
        GPIO.PWM(BUTTON, 50)  # an input


def test_unreferenced_pwm_stops_and_frees_the_channel(led):
    p = GPIO.PWM(LED, 100)
    p.start(50)
    del p
    gc.collect()
    assert wait_until(lambda: not [t for t in threading.enumerate()
                                   if t.name.startswith("FigLab.GPIO PWM")])
    GPIO.PWM(LED, 100)  # a new one is allowed, as in RPi.GPIO


def test_cleanup_stops_pwm(led):
    p = GPIO.PWM(LED, 100)
    p.start(50)
    GPIO.cleanup(LED)
    assert not p.running
    assert led.state(LED)["requested"] is False
    GPIO.setup(LED, GPIO.OUT)
    with pytest.raises(RuntimeError, match="as an output first"):
        p.start(50)  # it belonged to the old setup


def test_setup_input_stops_pwm(led):
    p = GPIO.PWM(LED, 100)
    p.start(50)
    GPIO.setup(LED, GPIO.IN)
    assert not p.running


def test_pin_info_shows_pwm(led):
    p = GPIO.PWM(LED, 60)
    p.start(30)
    assert GPIO.pin_info(LED)["pwm"] == {"frequency": 60, "duty_cycle": 30, "running": True}
    p.stop()


# -- events and PWM together (a simulated jumper wire) ----------------------------------------


def test_pwm_seen_through_a_wire_by_event_detection(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(LED, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(BUTTON, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    GPIO.simulator().connect(LED, BUTTON)
    rises = []
    GPIO.add_event_detect(BUTTON, GPIO.RISING, callback=rises.append)
    p = GPIO.PWM(LED, 50)
    p.start(50)
    time.sleep(0.5)
    p.stop()
    time.sleep(0.05)
    assert 15 <= len(rises) <= 30, len(rises)  # about 25 at 50 Hz
