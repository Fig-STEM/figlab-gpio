"""Software PWM, as RPi.GPIO's ``GPIO.PWM``.

On real hardware (libgpiod 2.x) each running PWM is timed by a small helper
process (``_pwm_worker.py``) that drives the line through the file descriptor
FigLab.GPIO already holds. A thread in the user's program would be held up by
Python's global interpreter lock whenever the program itself is busy: measured
on an Orange Pi 4 Pro, 1.5 ms servo pulses came out 5-12 ms during a busy loop
and up to 8 ms while polling ``GPIO.input()``. RPi.GPIO avoids that by timing
PWM in C. Elsewhere (libgpiod 1.x, the simulator, or if the helper can't
start) a thread does the same job.

Timing still comes from the OS scheduler, so other busy programs can stretch
a pulse now and then. ``cleanup()`` stops the PWM before it releases the line.
The helper doesn't reference the PWM object, so, as in RPi.GPIO, a PWM object
that is no longer referenced stops; if the program dies, the helper sees its
control pipe close, finishes the pulse, sets the pin LOW and exits.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from typing import TYPE_CHECKING, Any, Optional, Tuple

from .exceptions import GPIOError

if TYPE_CHECKING:
    from ._controller import Controller

NOT_AN_OUTPUT = "You must setup() the GPIO channel as an output first"
ALREADY_EXISTS = "A PWM object already exists for this GPIO channel"
BAD_DUTY_CYCLE = "dutycycle must have a value from 0.0 to 100.0"
BAD_FREQUENCY = "frequency must be greater than 0.0"

#: How often a steady 0% / 100% output looks for a new duty cycle or stop().
_STEADY_POLL = 0.02
#: The end of each pulse is reached by sleeping until this long before it and
#: then spinning: OS sleeps wake up 50-200 us late, which is a lot for a servo
#: (its whole range is 1 ms). Only for periods of at least _SPIN_MIN_PERIOD,
#: so at 50 Hz the spin costs about 1.5 % of a CPU.
_SPIN = 0.0003
_SPIN_MIN_PERIOD = 0.004
#: stop() lets a pulse that is going out finish, as RPi.GPIO does: a pulse cut
#: short (or left HIGH until stop() writes LOW) is a wrong position for a servo,
#: which keeps the last pulse it got. Pulses longer than this (PWM below 10 Hz,
#: blinking) end at once instead, so stop() and cleanup() don't wait long.
_FINISH_PULSES_UP_TO = 0.1


def _duty(value: Any) -> float:
    try:
        dc = float(value)
    except (TypeError, ValueError):
        raise ValueError(BAD_DUTY_CYCLE) from None
    if not 0.0 <= dc <= 100.0:
        raise ValueError(BAD_DUTY_CYCLE)
    return dc


def _frequency(value: Any) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        raise ValueError(BAD_FREQUENCY) from None
    if not f > 0.0 or f == float("inf"):
        raise ValueError(BAD_FREQUENCY)
    return f


class _Settings:
    """What the thread reads each period; shared with the PWM object."""

    def __init__(self, frequency: float) -> None:
        self.lock = threading.Lock()
        self.frequency = frequency
        self.duty_cycle = 0.0


_WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_pwm_worker.py")


class _Worker:
    """A running helper process; see ``_pwm_worker.py``."""

    def __init__(self, target: Tuple[int, str], frequency: float, duty_cycle: float) -> None:
        line_fd, mode = target
        read_end, self._control = os.pipe()
        try:
            self._proc = subprocess.Popen(
                [sys.executable, "-I", "-S", _WORKER, str(line_fd), str(read_end), mode],
                pass_fds=(line_fd, read_end),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                # Its own session, so Ctrl+C or a signal to the program's process
                # group doesn't kill it mid-pulse; it stops when the pipe closes.
                start_new_session=True,
            )
        except BaseException:
            os.close(self._control)
            raise
        finally:
            os.close(read_end)
        self.send(frequency, duty_cycle)

    def send(self, frequency: float, duty_cycle: float) -> None:
        self._write(f"{frequency!r} {duty_cycle!r}\n")

    def _write(self, text: str) -> None:
        try:
            os.write(self._control, text.encode())
        except OSError:
            pass  # it has exited; stop() tidies up

    def stop(self) -> None:
        """Ask it to finish the pulse and exit, and wait (at most ~1 s)."""
        self._write("S\n")
        try:
            os.close(self._control)
        except OSError:
            pass
        try:
            self._proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()


def _use_worker() -> bool:
    return bool(sys.executable) and os.environ.get("FIGLAB_GPIO_PWM", "") != "thread"


class SoftPWM:
    def __init__(self, controller: "Controller", channel: int, frequency: float) -> None:
        self._ctl = controller
        self._settings = _Settings(_frequency(frequency))
        self._thread: Optional[threading.Thread] = None
        self._worker: Optional[_Worker] = None
        self._stop = threading.Event()
        self._physical: Optional[int] = None
        controller._add_pwm(self, channel)  # sets self._physical and self._handle

    # -- RPi.GPIO API ---------------------------------------------------------------

    def start(self, dutycycle: float) -> None:
        """Start the output with a duty cycle from 0.0 to 100.0 (percent HIGH)."""
        dc = _duty(dutycycle)
        with self._ctl._lock:
            self._ctl._check_pwm(self)
            with self._settings.lock:
                self._settings.duty_cycle = dc
            if self._worker is not None:
                self._worker.send(self._settings.frequency, dc)
                return
            if self._thread is None:
                target = self._handle.pwm_target() if _use_worker() else None
                if target is not None:
                    try:
                        self._worker = _Worker(target, self._settings.frequency, dc)
                        return
                    except OSError:
                        pass  # can't start a process: time it in a thread instead
                self._stop = threading.Event()
                self._thread = threading.Thread(
                    target=_run, args=(self._settings, self._handle, self._stop),
                    name=f"FigLab.GPIO PWM pin {self._physical}", daemon=True)
                self._thread.start()

    def ChangeDutyCycle(self, dutycycle: float) -> None:  # noqa: N802 - RPi.GPIO's name
        dc = _duty(dutycycle)
        with self._settings.lock:
            self._settings.duty_cycle = dc
            worker = self._worker
            if worker is not None:
                worker.send(self._settings.frequency, dc)

    def ChangeFrequency(self, frequency: float) -> None:  # noqa: N802 - RPi.GPIO's name
        f = _frequency(frequency)
        with self._settings.lock:
            self._settings.frequency = f
            worker = self._worker
            if worker is not None:
                worker.send(f, self._settings.duty_cycle)

    def stop(self) -> None:
        """Stop the output and leave the pin LOW. ``start()`` may be called again.

        A pulse that is going out is finished first (up to 0.1 s), so a servo
        never gets a cut-short pulse as its last position.
        """
        worker, self._worker = self._worker, None
        thread, self._thread = self._thread, None
        if worker is not None:
            worker.stop()
        elif thread is None:
            return
        else:
            self._stop.set()
            if thread is not threading.current_thread():
                thread.join()
        try:
            self._handle.set(0)
        except Exception:
            pass  # already released (cleanup) or no longer an output

    def __del__(self) -> None:
        try:
            self.stop()
            self._ctl._remove_pwm(self)
        except Exception:
            pass

    # -- extras --------------------------------------------------------------------

    @property
    def frequency(self) -> float:
        return self._settings.frequency

    @property
    def duty_cycle(self) -> float:
        return self._settings.duty_cycle

    @property
    def running(self) -> bool:
        return self._thread is not None or self._worker is not None


def _run(settings: _Settings, handle: Any, stop: threading.Event) -> None:
    level: Optional[int] = None

    def write(v: int) -> None:
        nonlocal level
        if v != level:
            handle.set(v)
            level = v

    def sleep_until(t: float) -> bool:
        remaining = t - time.perf_counter()
        if remaining > 0:
            return stop.wait(remaining)
        return stop.is_set()

    def sleep_through(t: float, precisely: bool) -> None:
        """Sleep until t, even if stop() is called meanwhile."""
        remaining = t - time.perf_counter()
        if precisely:
            remaining -= _SPIN
        if remaining > 0:
            time.sleep(remaining)
        while precisely and time.perf_counter() < t:
            pass

    try:
        next_t = time.perf_counter()
        while not stop.is_set():
            with settings.lock:
                freq, dc = settings.frequency, settings.duty_cycle
            period = 1.0 / freq
            if dc <= 0.0 or dc >= 100.0:
                write(1 if dc >= 100.0 else 0)
                if stop.wait(min(period, _STEADY_POLL)):
                    break
                next_t = time.perf_counter()
                continue
            # The pulse is timed from when the pin has gone HIGH, which may be
            # a little after next_t (a slow write must not shorten it); the
            # period stays on schedule.
            write(1)
            rise = time.perf_counter()
            pulse = period * dc / 100.0
            if pulse <= _FINISH_PULSES_UP_TO:
                sleep_through(rise + pulse, precisely=period >= _SPIN_MIN_PERIOD)
            else:
                sleep_until(rise + pulse)
            write(0)
            if stop.is_set():
                break
            next_t += period
            if sleep_until(next_t):
                break
            now = time.perf_counter()
            if now - next_t > period:
                next_t = now  # fell behind (busy CPU): carry on, don't catch up
    except GPIOError:
        pass  # the line was reconfigured or released under us
