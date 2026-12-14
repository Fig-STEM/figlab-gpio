"""The libgpiod backends against fake bindings (both API versions), plus the
real gpiod 2.x package's types when it is installed.

These check our use of each API and the error translation. They do not show
that a pin works: that needs tests/test_hardware.py on a board.
"""

from __future__ import annotations

import errno

import pytest

import FigLab.GPIO as GPIO
from FigLab.GPIO._controller import Controller
from FigLab.GPIO.backends import Direction, Pull, gpiod_api_version, hardware_backend
from FigLab.GPIO.backends.gpiod_v1 import GpiodV1Backend
from FigLab.GPIO.backends.gpiod_v2 import GpiodV2Backend

from fakes import make_gpiod_v1, make_gpiod_v2


def zero_2w_kernel(kernel):
    # What Armbian's mainline kernel exposes on an Orange Pi Zero 2W.
    kernel.add_chip("7022000.pinctrl", 32)
    kernel.add_chip("300b000.pinctrl", 288)
    return kernel


def pi4_kernel(kernel):
    names = {0: "ID_SDA", 1: "ID_SCL", **{i: f"GPIO{i}" for i in range(2, 28)}}
    kernel.add_chip("pinctrl-bcm2711", 58, names)
    kernel.add_chip("raspberrypi-exp-gpio", 8)
    return kernel


def four_pro_kernel(kernel):
    kernel.add_chip("2000000.pinctrl", 352)
    kernel.add_chip("7025000.pinctrl", 64)
    return kernel


@pytest.fixture(params=["v1", "v2"])
def make_backend(request, kernel):
    def make():
        if request.param == "v2":
            return GpiodV2Backend(make_gpiod_v2(kernel), dev_dir=str(kernel.dev_dir))
        return GpiodV1Backend(make_gpiod_v1(kernel), dev_dir=str(kernel.dev_dir))

    make.version = request.param
    return make


def use(gpio_module, backend, board):
    ctl = Controller(env={})
    ctl.configure(board=board)
    ctl._backend = backend
    gpio_module._reset(ctl)
    return gpio_module


def test_api_version_detection(kernel):
    assert gpiod_api_version(make_gpiod_v2(kernel)) == 2
    assert gpiod_api_version(make_gpiod_v1(kernel)) == 1
    import types

    assert gpiod_api_version(types.ModuleType("gpiod")) is None
    assert isinstance(hardware_backend(make_gpiod_v2(kernel)), GpiodV2Backend)
    assert isinstance(hardware_backend(make_gpiod_v1(kernel)), GpiodV1Backend)
    with pytest.raises(GPIO.BackendUnavailableError, match="not the libgpiod binding"):
        hardware_backend(types.ModuleType("gpiod"))


def test_missing_gpiod_explains_how_to_install(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "gpiod", None)
    with pytest.raises(GPIO.BackendUnavailableError, match="python3-libgpiod"):
        hardware_backend()


def test_zero_2w_bcm17_is_line_226_on_second_chip(gpio, kernel, make_backend):
    zero_2w_kernel(kernel)
    use(GPIO, make_backend(), "orange-pi-zero-2w")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(17, GPIO.OUT, initial=GPIO.HIGH)
    line = kernel.line("300b000.pinctrl", 226)
    assert (line.used, line.consumer, line.direction, line.value) == (
        True, "FigLab.GPIO", "output", 1)
    GPIO.output(17, GPIO.LOW)
    assert line.value == 0
    assert not kernel.line("7022000.pinctrl", 17).used  # not the first chip's line 17
    GPIO.cleanup()
    assert (line.used, line.direction, line.bias) == (False, "input", "disabled")


def test_four_pro_pl_pins_use_the_r_controller(gpio, kernel, make_backend):
    four_pro_kernel(kernel)
    use(GPIO, make_backend(), "orange-pi-4-pro")
    GPIO.setmode(GPIO.BOARD)
    GPIO.setup(11, GPIO.IN, pull_up_down=GPIO.PUD_UP)  # BCM 17 = PL9
    GPIO.setup(29, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)  # BCM 5 = PD0
    assert kernel.line("7025000.pinctrl", 9).bias == "pull-up"
    assert kernel.line("2000000.pinctrl", 96).bias == "pull-down"
    assert GPIO.input(11) == 1 and GPIO.input(29) == 0


def test_pi4_inputs_and_pulls(gpio, kernel, make_backend):
    pi4_kernel(kernel)
    use(GPIO, make_backend(), "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    assert GPIO.input(27) == 1
    kernel.line("pinctrl-bcm2711", 27).external = 0  # button to ground
    assert GPIO.input(27) == 0
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
    assert kernel.line("pinctrl-bcm2711", 27).bias == "disabled"


def test_busy_line_names_its_owner(gpio, kernel, make_backend):
    zero_2w_kernel(kernel)
    line = kernel.line("300b000.pinctrl", 226)
    line.used, line.consumer = True, "my-other-script"
    use(GPIO, make_backend(), "orange-pi-zero-2w")
    GPIO.setmode(GPIO.BCM)
    with pytest.raises(GPIO.ChannelInUseError, match="my-other-script"):
        GPIO.setup(17, GPIO.OUT)


def test_busy_at_request_time(kernel, make_backend):
    # Another process takes the line between our check and our request.
    zero_2w_kernel(kernel)
    backend = make_backend()
    line = kernel.line("300b000.pinctrl", 226)
    line.used, line.consumer = True, "racer"
    with pytest.raises(GPIO.ChannelInUseError, match="racer"):
        backend.open_line("300b000.pinctrl", 226, direction=Direction.OUTPUT, pull=Pull.OFF,
                          value=0, description="BCM 17")


def test_permission_denied_mentions_gpio_group(gpio, kernel, make_backend):
    zero_2w_kernel(kernel)
    kernel.no_permission.update(kernel.chips)
    use(GPIO, make_backend(), "orange-pi-zero-2w")
    GPIO.setmode(GPIO.BCM)
    with pytest.raises(GPIO.GPIOPermissionError, match="gpio' group") as e:
        GPIO.setup(17, GPIO.IN)
    assert isinstance(e.value, PermissionError) and isinstance(e.value, RuntimeError)


def test_missing_chip_lists_what_exists(gpio, kernel, make_backend):
    kernel.add_chip("some-other-pinctrl", 32)
    use(GPIO, make_backend(), "orange-pi-zero-2w")
    GPIO.setmode(GPIO.BCM)
    with pytest.raises(GPIO.BackendUnavailableError, match="some-other-pinctrl"):
        GPIO.setup(17, GPIO.IN)


def test_wrong_line_name_refuses(gpio, kernel, make_backend):
    # A kernel whose line 17 is named GPIO5 means the mapping is wrong.
    kernel.add_chip("pinctrl-bcm2711", 58, {17: "GPIO5"})
    use(GPIO, make_backend(), "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    with pytest.raises(GPIO.BoardMismatchError):
        GPIO.setup(17, GPIO.OUT)
    assert not kernel.line("pinctrl-bcm2711", 17).used


def test_unnamed_or_differently_named_lines_are_fine(gpio, kernel, make_backend):
    kernel.add_chip("pinctrl-bcm2711", 58, {17: "LED_HEADER"})
    use(GPIO, make_backend(), "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(17, GPIO.OUT)
    GPIO.setup(27, GPIO.OUT)


def test_errno_translation(kernel, make_backend):
    zero_2w_kernel(kernel)
    backend = make_backend()
    handle = backend.open_line("300b000.pinctrl", 226, direction=Direction.INPUT,
                               pull=Pull.OFF, value=None, description="BCM 17")
    target = handle._req if make_backend.version == "v2" else handle._line

    def einval(*a, **k):
        raise OSError(errno.EINVAL, "Invalid argument")

    if make_backend.version == "v2":
        target.reconfigure_lines = einval
    else:
        target.set_config = einval
    with pytest.raises(GPIO.GPIOError, match="pull-up"):
        handle.reconfigure(Direction.INPUT, Pull.UP, None)
    with pytest.raises(GPIO.GPIOError, match="errno 22"):
        handle.reconfigure(Direction.INPUT, Pull.OFF, None)


def test_release_is_idempotent(kernel, make_backend):
    zero_2w_kernel(kernel)
    backend = make_backend()
    h = backend.open_line("300b000.pinctrl", 226, direction=Direction.OUTPUT, pull=Pull.OFF,
                          value=1, description="BCM 17")
    h.release()
    h.release()
    with pytest.raises(GPIO.GPIOError, match="released"):
        h.get()


def test_v1_old_libgpiod_without_bias(kernel):
    zero_2w_kernel(kernel)
    backend = GpiodV1Backend(make_gpiod_v1(kernel, with_bias=False), dev_dir=str(kernel.dev_dir))
    h = backend.open_line("300b000.pinctrl", 226, direction=Direction.INPUT, pull=Pull.OFF,
                          value=None, description="BCM 17")
    h.release()
    with pytest.raises(GPIO.GPIOError, match="1.5 or newer"):
        backend.open_line("300b000.pinctrl", 226, direction=Direction.INPUT, pull=Pull.UP,
                          value=None, description="BCM 17")


def test_v1_without_set_config_rerequests(kernel):
    zero_2w_kernel(kernel)
    backend = GpiodV1Backend(make_gpiod_v1(kernel, with_set_config=False),
                             dev_dir=str(kernel.dev_dir))
    h = backend.open_line("300b000.pinctrl", 226, direction=Direction.INPUT, pull=Pull.OFF,
                          value=None, description="BCM 17")
    h.reconfigure(Direction.OUTPUT, Pull.OFF, 1)
    line = kernel.line("300b000.pinctrl", 226)
    assert (line.used, line.direction, line.value) == (True, "output", 1)


def test_v1_closes_chips(kernel):
    zero_2w_kernel(kernel)
    backend = GpiodV1Backend(make_gpiod_v1(kernel), dev_dir=str(kernel.dev_dir))
    backend.line_info("300b000.pinctrl", 0)
    _, chip = backend._chips["300b000.pinctrl"]
    backend.close()
    assert chip.closed
    backend.line_info("300b000.pinctrl", 0)  # reopens after close


def test_chip_lookup_after_scanning_others(kernel, make_backend):
    four_pro_kernel(kernel)
    backend = make_backend()
    backend.line_info("7025000.pinctrl", 9)  # scans past 2000000.pinctrl
    backend.line_info("2000000.pinctrl", 96)


# -- the real gpiod 2.x package -------------------------------------------------------


def test_settings_are_valid_for_real_gpiod():
    gpiod = pytest.importorskip("gpiod")
    if gpiod_api_version(gpiod) != 2:
        pytest.skip("installed gpiod is not the 2.x API")
    b = GpiodV2Backend(gpiod)
    out = b._settings(Direction.OUTPUT, Pull.OFF, 1)
    assert out.direction == gpiod.line.Direction.OUTPUT
    assert out.output_value == gpiod.line.Value.ACTIVE
    for pull, bias in [(Pull.OFF, gpiod.line.Bias.DISABLED), (Pull.UP, gpiod.line.Bias.PULL_UP),
                       (Pull.DOWN, gpiod.line.Bias.PULL_DOWN)]:
        s = b._settings(Direction.INPUT, pull, None)
        assert (s.direction, s.bias) == (gpiod.line.Direction.INPUT, bias)
    # The functions and fields the backend calls exist in this version.
    import dataclasses
    import inspect

    assert callable(gpiod.request_lines) and callable(gpiod.is_gpiochip_device)
    assert {"used", "consumer", "direction", "name"} <= {
        f.name for f in dataclasses.fields(gpiod.LineInfo)}
    assert "label" in {f.name for f in dataclasses.fields(gpiod.ChipInfo)}
    for method in ("get_value", "set_value", "reconfigure_lines", "release",
                   "wait_edge_events", "read_edge_events", "fd"):
        assert hasattr(gpiod.LineRequest, method)
    from FigLab.GPIO.backends import Edge

    s = b._settings(Direction.INPUT, Pull.UP, None, Edge.FALLING)
    assert s.edge_detection == gpiod.line.Edge.FALLING and s.bias == gpiod.line.Bias.PULL_UP
    assert {"event_type", "timestamp_ns"} <= {f.name for f in dataclasses.fields(gpiod.EdgeEvent)}
    assert gpiod.EdgeEvent.Type.RISING_EDGE
    assert "consumer" in inspect.signature(gpiod.Chip.request_lines).parameters
    assert "event_buffer_size" in inspect.signature(gpiod.Chip.request_lines).parameters


def test_v1_rerequest_failure_drops_the_handle(kernel):
    zero_2w_kernel(kernel)
    backend = GpiodV1Backend(make_gpiod_v1(kernel, with_set_config=False),
                             dev_dir=str(kernel.dev_dir))
    h = backend.open_line("300b000.pinctrl", 226, direction=Direction.INPUT, pull=Pull.OFF,
                          value=None, description="BCM 17")

    def busy(*a, **k):
        raise OSError(errno.EBUSY, "busy")

    h._line.request = busy
    with pytest.raises(GPIO.ChannelInUseError):
        h.reconfigure(Direction.OUTPUT, Pull.OFF, 1)
    with pytest.raises(GPIO.GPIOError, match="released"):
        h.get()
    h.release()  # still safe


# -- edge events -------------------------------------------------------------------------------


def _wait_for(predicate, timeout=2.0):
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end and not predicate():
        time.sleep(0.005)
    return predicate()


def test_event_detection_through_the_backend(gpio, kernel, make_backend):
    pi4_kernel(kernel)
    use(GPIO, make_backend(), "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    fl = kernel.line("pinctrl-bcm2711", 27)
    calls = []
    GPIO.add_event_detect(27, GPIO.FALLING, callback=calls.append)
    assert fl.edge == "falling" and fl.bias == "pull-up" and fl.used
    fl.drive(0)  # pressed: falling edge
    fl.drive(None)  # released: rising, not watched
    assert _wait_for(lambda: calls == [27])
    GPIO.remove_event_detect(27)
    assert fl.edge == "none" and fl.used and fl.direction == "input"
    GPIO.cleanup()
    assert not fl.used


def test_wait_for_edge_through_the_backend(gpio, kernel, make_backend):
    import threading

    pi4_kernel(kernel)
    use(GPIO, make_backend(), "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    fl = kernel.line("pinctrl-bcm2711", 27)
    threading.Timer(0.05, fl.drive, args=(1,)).start()
    assert GPIO.wait_for_edge(27, GPIO.RISING, timeout=2000) == 27
    assert fl.edge == "none"
    assert GPIO.wait_for_edge(27, GPIO.RISING, timeout=50) is None


def test_output_clears_edge_detection(gpio, kernel, make_backend):
    pi4_kernel(kernel)
    use(GPIO, make_backend(), "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(27, GPIO.IN)
    GPIO.add_event_detect(27, GPIO.BOTH)
    fl = kernel.line("pinctrl-bcm2711", 27)
    assert fl.edge == "both"
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)  # input again: kept
    assert (fl.edge, fl.bias) == ("both", "pull-up")
    GPIO.setup(27, GPIO.OUT, initial=GPIO.HIGH)
    assert (fl.edge, fl.direction, fl.value) == ("none", "output", 1)


def test_v1_rerequests_for_edges_instead_of_set_config(gpio, kernel):
    # set_config can't switch a 1.x line to or from edge events (the fake
    # refuses it as the kernel does), so the backend must re-request.
    pi4_kernel(kernel)
    use(GPIO, GpiodV1Backend(make_gpiod_v1(kernel), dev_dir=str(kernel.dev_dir)),
        "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    kernel.calls.clear()
    GPIO.add_event_detect(27, GPIO.RISING)
    GPIO.remove_event_detect(27)
    ops = [c[0] for c in kernel.calls]
    assert "set_config" not in ops and ops.count("request") == 2
    reqs = [c for c in kernel.calls if c[0] == "request"]
    assert reqs[0][3] == 5 and reqs[0][4] == 32  # LINE_REQ_EV_RISING_EDGE, pull-up flag
    assert reqs[1][3] == 2  # back to LINE_REQ_DIR_IN
    kernel.calls.clear()
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)  # no events: set_config is fine
    assert [c[0] for c in kernel.calls] == ["set_config"]


def test_pwm_through_the_backend(gpio, kernel, make_backend):
    import time

    pi4_kernel(kernel)
    use(GPIO, make_backend(), "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(18, GPIO.OUT)
    p = GPIO.PWM(18, 100)
    p.start(50)
    time.sleep(0.2)
    p.stop()
    writes = [c for c in kernel.calls if c[0] == "set_value" and c[1] == 18]
    assert len(writes) > 10  # toggled many times
    assert kernel.line("pinctrl-bcm2711", 18).value == 0  # stopped LOW


def test_v2_rearms_edges_when_a_watched_input_is_reconfigured(gpio, kernel):
    pi4_kernel(kernel)
    use(GPIO, GpiodV2Backend(make_gpiod_v2(kernel), dev_dir=str(kernel.dev_dir)),
        "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    GPIO.add_event_detect(27, GPIO.RISING)
    kernel.calls.clear()
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    edges = [list(c[1].values())[0].edge_detection.name for c in kernel.calls
             if c[0] == "reconfigure_lines"]
    assert edges == ["NONE", "RISING"]  # off, then on again after the pull change


@pytest.mark.parametrize("edge", [GPIO.RISING, GPIO.BOTH])
def test_arming_glitch_is_dropped(gpio, kernel, make_backend, edge):
    """Turning on edge detection while a pin is HIGH makes the 4 Pro's kernel
    report a rising edge that never happened; it must not reach callbacks."""
    import time

    kernel.arming_glitch = True
    pi4_kernel(kernel)
    use(GPIO, make_backend(), "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)  # idle HIGH, like a button
    calls = []
    GPIO.add_event_detect(27, edge, callback=calls.append)
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)  # the re-arm on reconfigure, too
    time.sleep(0.05)
    assert calls == [] and GPIO.event_detected(27) is False
    fl = kernel.line("pinctrl-bcm2711", 27)
    fl.drive(0)
    fl.drive(1)  # a real press and release still count
    assert _wait_for(lambda: len(calls) == (1 if edge == GPIO.RISING else 2))


def test_wait_for_edge_ignores_the_arming_glitch(gpio, kernel, make_backend):
    kernel.arming_glitch = True
    pi4_kernel(kernel)
    use(GPIO, make_backend(), "raspberry-pi-4-b")
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    assert GPIO.wait_for_edge(27, GPIO.RISING, timeout=50) is None
