"""The PWM helper process (_pwm_worker.py), driving a pipe instead of a line."""

import os
import struct
import threading
import time

import pytest

import FigLab.GPIO as GPIO
from FigLab.GPIO import _pwm

LED = 18


class PipeLine:
    """The far end of the helper's pipe: records (level, monotonic time)."""

    def __init__(self):
        self.read_fd, self.write_fd = os.pipe()
        self.records = []
        self._buf = b""
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self):
        while True:
            data = os.read(self.read_fd, 4096)
            if not data:
                return
            self._buf += data
            while len(self._buf) >= 9:
                rec, self._buf = self._buf[:9], self._buf[9:]
                self.records.append(struct.unpack("=Bd", rec))

    def target(self):
        return self.write_fd, "pipe"

    def close(self):
        os.close(self.write_fd)  # the helper has its own copy until it exits
        self._thread.join(timeout=5)
        os.close(self.read_fd)

    def highs(self, since=0.0, until=float("inf")):
        """Widths (ms) of the HIGH pulses that started in [since, until)."""
        out = []
        for (v1, t1), (v2, t2) in zip(self.records, self.records[1:]):
            if v1 == 1 and v2 == 0 and since <= t1 < until:
                out.append((t2 - t1) * 1e3)
        return out



def full_width(highs, lo, hi):
    """Every pulse is at least lo ms: the helper never cuts one short. All but
    an occasional one end before hi ms: a busy shared test machine (CI) can
    pause the helper for a few ms and stretch a pulse."""
    late = [h for h in highs if h >= hi]
    return bool(highs) and min(highs) > lo and len(late) <= max(1, len(highs) // 10)


@pytest.fixture
def line():
    pl = PipeLine()
    yield pl
    pl.close()


def test_helper_pulses_and_stops_cleanly(line):
    w = _pwm._Worker(line.target(), 50, 25)  # 5 ms every 20 ms
    time.sleep(0.25)
    w.stop()
    assert w._proc.returncode == 0
    highs = line.highs()
    assert len(highs) >= 8
    assert full_width(highs, 4.8, 7.0), highs
    assert line.records[-1][0] == 0


def test_stop_finishes_the_pulse_going_out(line):
    for _ in range(6):
        w = _pwm._Worker(line.target(), 50, 25)
        time.sleep(0.03 + (time.monotonic() % 0.02))
        w.stop()
    highs = line.highs()
    assert full_width(highs, 4.8, 7.0), highs


def test_helper_stops_when_the_program_goes_away(line):
    """If the program dies, the control pipe closes: the helper finishes and
    sets the line LOW by itself."""
    w = _pwm._Worker(line.target(), 50, 25)
    time.sleep(0.1)
    os.close(w._control)  # what the kernel does when the program dies
    w._proc.wait(timeout=2)
    assert line.records[-1][0] == 0


def test_busy_program_doesnt_stretch_pulses(line):
    """The reason for the helper: a thread in the program waits for Python's
    global lock while the program is busy, stretching pulses by up to 5 ms."""
    w = _pwm._Worker(line.target(), 50, 7.5)  # a servo's centre: 1.5 ms
    time.sleep(0.05)
    start = time.monotonic()
    x = 0
    while time.monotonic() < start + 0.5:
        x += 1
    end = time.monotonic()
    w.stop()
    highs = line.highs(start, end)
    assert len(highs) >= 20
    late = [h for h in highs if not 1.3 < h < 2.5]
    assert len(late) <= 2, highs  # allow for a loaded test machine


def test_steady_levels_and_changes(line):
    w = _pwm._Worker(line.target(), 50, 100)
    time.sleep(0.05)
    assert [v for v, _ in line.records] == [1]
    w.send(50, 0)
    time.sleep(0.05)
    w.send(100, 50)  # 5 ms every 10 ms
    t = time.monotonic()
    time.sleep(0.2)
    w.stop()
    highs = line.highs(t)
    assert len(highs) >= 12 and full_width(highs, 4.8, 7.0), highs


@pytest.fixture
def pwm_on_pipe(sim, line, monkeypatch):
    """GPIO.PWM in simulation, with the helper driving a pipe."""
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(LED, GPIO.OUT)
    ctl = GPIO._state
    handle = ctl._channels[ctl.resolve(LED).physical].handle
    monkeypatch.setattr(handle, "pwm_target", line.target, raising=False)
    return line


def test_gpio_pwm_uses_the_helper(pwm_on_pipe):
    line = pwm_on_pipe
    p = GPIO.PWM(LED, 50)
    p.start(25)
    assert p._worker is not None and p._thread is None and p.running
    time.sleep(0.15)
    t1 = time.monotonic()
    p.ChangeDutyCycle(50)  # 10 ms
    time.sleep(0.15)
    t2 = time.monotonic()
    p.ChangeFrequency(100)  # 5 ms
    time.sleep(0.15)
    proc = p._worker._proc
    p.stop()
    assert proc.returncode == 0 and not p.running
    assert GPIO.input(LED) == 0
    # Changes apply from the next period; allow 50 ms (2.5 periods) for them.
    before, middle, after = (line.highs(until=t1), line.highs(t1 + 0.05, t2),
                             line.highs(t2 + 0.05))
    assert full_width(before, 4.8, 7.0), before
    assert full_width(middle, 9.8, 12.0), middle
    assert full_width(after, 4.8, 7.0), after
    p.start(10)  # restarts with a new helper
    assert p._worker is not None and p._worker._proc is not proc
    GPIO.cleanup()  # stops it
    assert not p.running


def test_thread_is_used_when_asked(pwm_on_pipe, monkeypatch):
    monkeypatch.setenv("FIGLAB_GPIO_PWM", "thread")
    p = GPIO.PWM(LED, 50)
    p.start(25)
    assert p._worker is None and p._thread is not None
    p.stop()


def test_thread_is_used_when_the_helper_cant_start(pwm_on_pipe, monkeypatch):
    def fail(*a, **k):
        raise OSError("no processes left")

    monkeypatch.setattr(_pwm.subprocess, "Popen", fail)
    p = GPIO.PWM(LED, 50)
    p.start(25)
    assert p._worker is None and p._thread is not None
    p.stop()
