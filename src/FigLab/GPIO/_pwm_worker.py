"""The helper process that times software PWM (see ``_pwm.py``).

A thread in the user's program can't time pulses well: while the program's
own code runs, Python's global interpreter lock holds the thread up for up to
5 ms (measured on an Orange Pi 4 Pro: 1.5 ms servo pulses came out 5-12 ms
during a busy loop). RPi.GPIO avoids that by timing PWM in C; FigLab.GPIO times
it in this separate process, which has its own interpreter.

Run as ``python -I -S _pwm_worker.py LINE_FD CONTROL_FD MODE``:

- LINE_FD: what to drive. MODE ``gpio-v2`` means a GPIO character-device line
  request (uAPI v2) holding one line; ``pipe`` means a pipe that gets a
  9-byte record per write, the level and ``time.monotonic()`` (for tests).
- CONTROL_FD: commands, one per line: ``FREQUENCY DUTY_CYCLE`` or ``S`` (stop).
  End of file (the program exited or was killed) also stops.

When stopping, a pulse that is going out is finished, then the line is set
LOW. Only the standard library is used, so start-up is quick.
"""

import os
import select
import signal
import struct
import sys
import time

#: How edges are timed, for periods of at least SPIN_MIN_PERIOD. A servo's whole
#: range is 1 ms, but one long sleep can wake far too late: on an otherwise idle
#: board the CPU drops into a deep idle state and slows down, and on an Orange Pi
#: 4 Pro the helper woke a median 216 us and up to 720 us late. So it sleeps
#: normally until APPROACH before an edge, then takes short naps of NAP seconds
#: (the kernel keeps a CPU that sleeps this briefly in its shallowest idle state,
#: which wakes in microseconds), then spins the last SPIN. At 50 Hz this costs a
#: few percent of one CPU, like the spinning it replaces.
APPROACH = 0.002
NAP = 0.0001
SPIN = 0.0001
SPIN_MIN_PERIOD = 0.004
#: Pulses longer than this (below 10 Hz: blinking) end at once when stopping.
FINISH_PULSES_UP_TO = 0.1
#: How often a steady 0 % / 100 % output looks for commands without one
#: arriving (only matters if the control pipe misbehaves).
STEADY_POLL = 1.0

#: _IOWR(0xB4, 0x0F, struct gpio_v2_line_values): set the request's lines.
GPIO_V2_LINE_SET_VALUES_IOCTL = 0xC010B40F


def _writer(line_fd, mode):
    if mode == "gpio-v2":
        import fcntl

        high = struct.pack("=QQ", 1, 1)  # bits, mask: line 0 of the request
        low = struct.pack("=QQ", 0, 1)

        def write(v):
            fcntl.ioctl(line_fd, GPIO_V2_LINE_SET_VALUES_IOCTL, high if v else low)

    elif mode == "pipe":

        def write(v):
            os.write(line_fd, struct.pack("=Bd", 1 if v else 0, time.monotonic()))

    else:
        raise SystemExit("unknown mode " + mode)
    return write


class Commands:
    """Reads the control pipe; ``wait()`` doubles as an interruptible sleep."""

    def __init__(self, fd):
        self.fd = fd
        self.buffer = b""
        self.frequency = None
        self.duty_cycle = None
        self.stopping = False
        os.set_blocking(fd, False)

    def wait(self, timeout):
        """Wait up to timeout seconds (None: forever) for commands; apply them."""
        if self.stopping:
            return
        ready, _, _ = select.select([self.fd], [], [], None if timeout is None else max(0.0, timeout))
        if ready:
            self.read()

    def read(self):
        try:
            data = os.read(self.fd, 4096)
        except BlockingIOError:
            return
        if not data:
            self.stopping = True
            return
        self.buffer += data
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            words = line.split()
            if words == [b"S"]:
                self.stopping = True
            elif len(words) == 2:
                self.frequency, self.duty_cycle = float(words[0]), float(words[1])

    def sleep_until(self, t):
        """Sleep until t, handling commands; returns early when stopping."""
        while not self.stopping:
            remaining = t - time.perf_counter()
            if remaining <= 0:
                return
            self.wait(remaining)


def run(line_fd, control_fd, mode):
    write_line = _writer(line_fd, mode)
    level = [None]

    def write(v):
        if v != level[0]:
            write_line(v)
            level[0] = v

    def spin_until(t):
        while time.perf_counter() < t:
            pass

    def approach(t):
        """Nap, then spin, until t. Commands wait; t is at most APPROACH away
        (or a pulse long), so nothing waits long."""
        while True:
            remaining = t - time.perf_counter() - SPIN
            if remaining <= 0:
                break
            time.sleep(min(NAP, remaining))
        spin_until(t)

    cmd = Commands(control_fd)
    while cmd.frequency is None and not cmd.stopping:
        cmd.wait(None)

    try:
        next_t = time.perf_counter()
        while not cmd.stopping:
            period = 1.0 / cmd.frequency
            dc = cmd.duty_cycle
            if dc <= 0.0 or dc >= 100.0:
                write(1 if dc >= 100.0 else 0)
                cmd.wait(STEADY_POLL)
                next_t = time.perf_counter()
                continue
            precise = period >= SPIN_MIN_PERIOD
            # Never approach for longer than a quarter of the period, so fast
            # PWM doesn't spend most of its time napping.
            lead = min(APPROACH, period / 4)
            if precise:
                # Wake early and close in, so the pulse starts on time and the
                # CPU is awake and fast for both edges.
                cmd.sleep_until(next_t - lead)
                if cmd.stopping:
                    break
                approach(next_t)
            rise = time.perf_counter()
            write(1)
            pulse = period * dc / 100.0
            end = rise + pulse
            if pulse <= FINISH_PULSES_UP_TO:
                # Never cut a pulse short: a servo keeps the last pulse it got.
                if precise:
                    remaining = end - time.perf_counter() - lead
                    if remaining > 0:
                        time.sleep(remaining)
                    approach(end)
                else:
                    remaining = end - time.perf_counter()
                    if remaining > 0:
                        time.sleep(remaining)
            else:
                cmd.sleep_until(end)
            write(0)
            cmd.wait(0)  # pick up commands that came during the pulse
            next_t += period
            now = time.perf_counter()
            if now - next_t > period:
                next_t = now  # fell behind (busy CPU): carry on, don't catch up
            if not precise:
                cmd.sleep_until(next_t)
    finally:
        try:
            write_line(0)
        except OSError:
            pass  # the line was released under us


def main(argv):
    # Ctrl+C is for the user's program, which stops this process itself (and
    # if it dies, the control pipe closes).
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:  # real-time priority when allowed (root, or RLIMIT_RTPRIO); else as is
        os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(10))
    except (AttributeError, OSError):
        pass
    run(int(argv[1]), int(argv[2]), argv[3])


if __name__ == "__main__":
    main(sys.argv)
