"""The interactive walk tests, driven by a scripted "person" on the simulator."""

from __future__ import annotations

import json
import re
import time
from typing import List, Optional

import pytest

from FigLab.GPIO import _walk
from FigLab.GPIO._controller import Controller
from FigLab.GPIO.__main__ import main
from FigLab.GPIO.exceptions import GPIOError as GPIO_ERROR


@pytest.fixture(params=["raspberry-pi-4-b", "orange-pi-4-pro"])
def ctl(request, tmp_path):
    c = Controller(root=str(tmp_path / "root"), env={})
    c.configure(board=request.param, backend="simulation")
    yield c
    c.warnings = False
    c.cleanup()


GPIO_PHYSICAL = [3, 5, 7, 8, 10, 11, 12, 13, 15, 16, 18, 19, 21, 22, 23, 24, 26, 27, 28, 29,
                 31, 32, 33, 35, 36, 37, 38, 40]


class Person:
    """Touches a grounded wire to a pin each time the walk asks for one.

    ``plan`` maps an asked-for physical pin to the pins touched on each try;
    by default the person touches the pin asked for.
    """

    def __init__(self, ctl: Controller, plan: Optional[dict] = None,
                 stop_after: Optional[int] = None) -> None:
        self.ctl = ctl
        self.sim = ctl.simulator()
        self.plan = {k: list(v) for k, v in (plan or {}).items()}
        self.stop_after = stop_after
        self.lines: List[str] = []
        self.touch: Optional[int] = None
        self.polls = 0
        self.asked = 0

    def out(self, line: str) -> None:
        self.lines.append(line)
        m = re.match(r"\[\d+/\d+\] Touch pin (\d+)", line)
        if m:
            self.asked += 1
            if self.stop_after is not None and self.asked > self.stop_after:
                raise KeyboardInterrupt
            asked = int(m.group(1))
            tries = self.plan.get(asked)
            self.touch = tries.pop(0) if tries else asked
            self.polls = 0

    def sleep(self, _seconds: float) -> None:
        if self.touch is None:
            return
        bcm = self.ctl.board().by_physical(self.touch).bcm
        self.polls += 1
        if self.polls == 2:
            self.sim.set_input(bcm, 0)
        elif self.polls == 30:  # long enough to settle, then let go
            self.sim.set_input(bcm, None)
            self.touch = None


def run_inputs(ctl, person, **kw):
    return _walk.walk_inputs(ctl, out=person.out, sleep=person.sleep, **kw)


def test_input_walk_all_pins_ok(ctl, tmp_path):
    person = Person(ctl)
    report = tmp_path / "walk.json"
    assert run_inputs(ctl, person, report=str(report)) == 0
    assert person.asked == 28
    assert "28/28 OK" in "\n".join(person.lines)
    data = json.loads(report.read_text())
    assert data["walk"] == "inputs"
    assert sorted(int(k) for k in data["pins"]) == GPIO_PHYSICAL
    assert all(v["result"] == "ok" for v in data["pins"].values())
    assert ctl.active_channels() == []  # cleaned up


def test_input_walk_allows_a_slip_then_retries(ctl):
    person = Person(ctl, plan={11: [13, 11]})
    assert run_inputs(ctl, person) == 0
    text = "\n".join(person.lines)
    assert "WRONG: expected pin 11, but pin(s) 13 read LOW" in text
    assert "Touch pin 11 (BCM 17" in text and "again" in text


def test_input_walk_reports_a_pin_that_never_reads_low(ctl):
    # As if the map were wrong: touching pin 11 always shows up as pin 13.
    person = Person(ctl, plan={11: [13, 13, 13]})
    assert run_inputs(ctl, person) == 1
    assert "wrong: pins 11" in "\n".join(person.lines)


def test_input_walk_reports_a_pin_without_edge_detection(ctl, monkeypatch):
    real = ctl.add_event_detect

    def no_irq_on_pin_11(channel, edge, *a, **k):
        if channel == 11:
            raise GPIO_ERROR("Failed to add edge detection on BCM 17: no interrupt")
        return real(channel, edge, *a, **k)

    monkeypatch.setattr(ctl, "add_event_detect", no_irq_on_pin_11)
    person = Person(ctl)
    assert run_inputs(ctl, person) == 1
    text = "\n".join(person.lines)
    assert "no-edge: pins 11" in text and "27/28 OK" in text
    assert "reads LOW, but edge detection saw nothing" in text


def test_input_walk_refuses_to_start_with_a_pin_already_low(ctl):
    ctl.simulator().set_input(17, 0)
    person = Person(ctl)
    assert run_inputs(ctl, person) == 1
    assert person.asked == 0
    assert "read LOW with nothing touching them: 11" in "\n".join(person.lines)


def test_input_walk_skips_a_pin_held_by_a_driver(ctl):
    ctl.simulator().claim(14, "serial")
    person = Person(ctl)
    assert run_inputs(ctl, person) == 1
    assert person.asked == 27
    assert "skipped: pins 8" in "\n".join(person.lines)


def test_input_walk_stopped_early(ctl):
    person = Person(ctl, stop_after=3)
    assert run_inputs(ctl, person) == 1
    text = "\n".join(person.lines)
    assert "Stopped." in text and "3/28 OK" in text and "not tested: pins 8, 10, 11" in text
    assert ctl.active_channels() == []


def test_output_walk(ctl, tmp_path):
    answers = {3: "y", 5: "d", 7: "n"}
    seen = []

    def ask(prompt):
        physical = int(re.search(r"pin (\d+)", prompt).group(1))
        seen.append(physical)
        info = ctl.pin_info(physical)
        assert info["direction"] == "output"  # the named pin is the one blinking
        time.sleep(0.01)  # watch it blink
        if physical == 8:
            return "q"
        return answers.get(physical, "y")

    sim = ctl.simulator()  # cleanup() closes it, so keep it for its history
    lines: List[str] = []
    report = tmp_path / "out.json"
    assert _walk.walk_outputs(ctl, out=lines.append, ask=ask, blink=0.001,
                              report=str(report)) == 1
    assert seen == [3, 5, 7, 8]
    text = "\n".join(lines)
    assert "1/28 OK" in text and "dim: pins 5" in text and "no-light: pins 7" in text
    pins = json.loads(report.read_text())["pins"]
    assert pins["3"]["result"] == "ok" and pins["8"]["result"] == "not tested"
    assert ctl.active_channels() == []
    # It really blinked: pin 3 was driven both HIGH and LOW.
    writes = {e.detail.get("value") for e in sim.history if e.op == "set"}
    assert writes >= {0, 1}


def test_output_walk_asks_again_on_enter_alone(ctl):
    replies = iter(["", "maybe", "y"] + ["y"] * 27)
    prompts: List[str] = []

    def ask(prompt):
        prompts.append(prompt)
        return next(replies)

    assert _walk.walk_outputs(ctl, out=lambda s: None, ask=ask, blink=0.001) == 0
    assert len(prompts) == 30 and prompts[0] == prompts[1] == prompts[2]


def test_walk_needs_inputs_or_outputs(capsys):
    with pytest.raises(SystemExit):
        main(["--board", "raspberry-pi-4-b", "--backend", "simulation", "walk"])
    assert "walk needs 'inputs' or 'outputs'" in capsys.readouterr().err
