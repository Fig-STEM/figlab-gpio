"""The public API, run on the simulation backend for each kind of board."""

from __future__ import annotations

import subprocess
import sys
import warnings

import pytest

import FigLab.GPIO as GPIO
from FigLab.GPIO.backends import Direction


def test_constants_match_rpi_gpio():
    assert (GPIO.BOARD, GPIO.BCM) == (10, 11)
    assert (GPIO.OUT, GPIO.IN, GPIO.LOW, GPIO.HIGH) == (0, 1, 0, 1)
    assert (GPIO.PUD_OFF, GPIO.PUD_DOWN, GPIO.PUD_UP) == (20, 21, 22)
    assert (GPIO.RISING, GPIO.FALLING, GPIO.BOTH) == (31, 32, 33)
    assert (GPIO.SERIAL, GPIO.SPI, GPIO.I2C, GPIO.HARD_PWM, GPIO.UNKNOWN) == (40, 41, 42, 43, -1)


# -- numbering -----------------------------------------------------------------------


def test_setmode_and_getmode(sim):
    assert GPIO.getmode() is None
    GPIO.setmode(GPIO.BCM)
    GPIO.setmode(GPIO.BCM)  # same mode again is fine
    assert GPIO.getmode() == GPIO.BCM
    with pytest.raises(ValueError, match="different mode"):
        GPIO.setmode(GPIO.BOARD)
    with pytest.raises(ValueError):
        GPIO.setmode(99)


def test_setup_needs_a_mode(sim):
    with pytest.raises(RuntimeError, match="setmode"):
        GPIO.setup(17, GPIO.OUT)


def test_bcm_and_board_reach_the_same_pin(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(17, GPIO.OUT, initial=GPIO.HIGH)
    assert GPIO.simulator().level(17) == 1
    GPIO.cleanup()
    GPIO.setmode(GPIO.BOARD)
    GPIO.setup(11, GPIO.OUT, initial=GPIO.HIGH)
    assert GPIO.simulator().state(17)["requested"]
    assert GPIO.pin_info(11)["bcm"] == 17


@pytest.mark.parametrize("bad", [28, 40, -1, 100])
def test_invalid_bcm_channel(sim, bad):
    GPIO.setmode(GPIO.BCM)
    with pytest.raises(ValueError, match="invalid"):
        GPIO.setup(bad, GPIO.IN)


@pytest.mark.parametrize("pin, kind", [(1, "3.3V"), (2, "5V"), (6, "GND"), (39, "GND")])
def test_power_pins_are_not_gpio(sim, pin, kind):
    GPIO.setmode(GPIO.BOARD)
    with pytest.raises(ValueError, match=f"pin {pin} is {kind}"):
        GPIO.setup(pin, GPIO.IN)


@pytest.mark.parametrize("bad", [0, 41, 99])
def test_invalid_board_channel(sim, bad):
    GPIO.setmode(GPIO.BOARD)
    with pytest.raises(ValueError, match="no pin"):
        GPIO.setup(bad, GPIO.IN)


@pytest.mark.parametrize("bad", ["17", 17.0, True, None])
def test_channel_must_be_an_integer(sim, bad):
    GPIO.setmode(GPIO.BCM)
    with pytest.raises(ValueError, match="integer"):
        GPIO.setup(bad, GPIO.IN)


# -- inputs ---------------------------------------------------------------------------


def test_input_pulls(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(5, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    GPIO.setup(6, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    GPIO.setup(13, GPIO.IN)
    assert GPIO.input(5) == GPIO.HIGH
    assert GPIO.input(6) == GPIO.LOW
    assert GPIO.input(13) == GPIO.LOW
    assert GPIO.simulator().state(5)["pull"] == "up"
    assert GPIO.simulator().state(13)["pull"] == "off"


def test_input_follows_what_drives_it(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    sim_ = GPIO.simulator()
    sim_.set_input(27, 0)  # button pressed to ground
    assert GPIO.input(27) == 0
    sim_.set_input(27, None)  # released: the pull-up wins
    assert GPIO.input(27) == 1


def test_input_before_setup(sim):
    GPIO.setmode(GPIO.BCM)
    with pytest.raises(RuntimeError, match="setup"):
        GPIO.input(17)


def test_bad_setup_arguments(sim):
    GPIO.setmode(GPIO.BCM)
    with pytest.raises(ValueError, match="direction"):
        GPIO.setup(17, 5)
    with pytest.raises(ValueError, match="pull_up_down"):
        GPIO.setup(17, GPIO.IN, pull_up_down=1)
    with pytest.raises(ValueError, match="not valid for outputs"):
        GPIO.setup(17, GPIO.OUT, pull_up_down=GPIO.PUD_UP)
    with pytest.raises(ValueError, match="not valid for inputs"):
        GPIO.setup(17, GPIO.IN, initial=GPIO.HIGH)
    with pytest.raises(ValueError, match="Invalid output state"):
        GPIO.setup(17, GPIO.OUT, initial="on")
    assert GPIO.active_channels() == []


# -- outputs ----------------------------------------------------------------------------


def test_output_starts_low_without_initial(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(18, GPIO.OUT)
    assert GPIO.simulator().level(18) == 0


def test_output_levels(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(17, GPIO.OUT)
    s = GPIO.simulator()
    for value, level in [(GPIO.HIGH, 1), (GPIO.LOW, 0), (True, 1), (False, 0), (5, 1), (0, 0)]:
        GPIO.output(17, value)
        assert s.level(17) == level
        assert GPIO.input(17) == level  # reading an output returns its level


def test_output_lists(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup([17, 27, 22], GPIO.OUT)
    s = GPIO.simulator()
    GPIO.output([17, 27, 22], GPIO.HIGH)
    assert [s.level(c) for c in (17, 27, 22)] == [1, 1, 1]
    GPIO.output((17, 27, 22), (0, 1, 0))
    assert [s.level(c) for c in (17, 27, 22)] == [0, 1, 0]
    with pytest.raises(RuntimeError, match="Number of channels"):
        GPIO.output([17, 27], [1])


def test_output_on_input_or_unset_channel(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(17, GPIO.IN)
    with pytest.raises(RuntimeError, match="OUTPUT"):
        GPIO.output(17, 1)
    with pytest.raises(RuntimeError, match="setup"):
        GPIO.output(27, 1)


def test_output_with_bad_value_changes_nothing(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup([17, 27], GPIO.OUT)
    with pytest.raises(ValueError):
        GPIO.output([17, 27], [1, "x"])
    assert GPIO.simulator().level(17) == 0


def test_setup_again_reconfigures_same_request(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(17, GPIO.OUT, initial=1)
    GPIO.setup(17, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    s = GPIO.simulator()
    assert [e.op for e in s.history].count("request") == 1
    assert s.state(17)["direction"] == "input"
    assert GPIO.input(17) == 0


# -- busy lines, warnings ---------------------------------------------------------------


def test_line_held_by_someone_else(sim):
    GPIO.simulator().claim(17, "spi1")
    GPIO.setmode(GPIO.BCM)
    with pytest.raises(GPIO.ChannelInUseError, match='"spi1"') as e:
        GPIO.setup(17, GPIO.OUT)
    assert isinstance(e.value, RuntimeError)
    assert e.value.consumer == "spi1"


def test_warns_when_pin_already_driven(sim):
    GPIO.simulator().set_hardware_state(17, Direction.OUTPUT, 1)
    GPIO.setmode(GPIO.BCM)
    with pytest.warns(RuntimeWarning, match="already in use"):
        GPIO.setup(17, GPIO.OUT)


def test_warns_about_pull_down_on_a_pin_the_board_holds_high(sim):
    GPIO.setmode(GPIO.BCM)
    held = [b for b in range(2, 28) if GPIO.pin_info(b)["held_high"]]
    if not held:
        pytest.skip("no held-high pins known for this board")
    with pytest.warns(RuntimeWarning, match="held HIGH by the board"):
        GPIO.setup(held[0], GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        GPIO.setup(held[0], GPIO.IN, pull_up_down=GPIO.PUD_UP)
        GPIO.setup(held[0], GPIO.IN)
        free = next(b for b in range(2, 28) if b not in held)
        GPIO.setup(free, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    GPIO.setwarnings(False)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        GPIO.setup(held[0], GPIO.IN, pull_up_down=GPIO.PUD_DOWN)


def test_setwarnings_false(sim):
    GPIO.simulator().set_hardware_state(17, Direction.OUTPUT, 1)
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        GPIO.setup(17, GPIO.OUT)
        GPIO.cleanup()
        GPIO.cleanup()  # nothing to clean up, but warnings are off


# -- cleanup -------------------------------------------------------------------------------


def test_cleanup_all(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(17, GPIO.OUT, initial=1)
    GPIO.setup(5, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    s = GPIO.simulator()
    GPIO.cleanup()
    for bcm in (17, 5):
        st = s.state(bcm)
        assert st["direction"] == "input" and st["pull"] == "off" and not st["requested"]
    assert GPIO.getmode() is None
    assert GPIO.active_channels() == []


def test_cleanup_one_channel(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup([17, 27], GPIO.OUT, initial=1)
    GPIO.cleanup(17)
    s = GPIO.simulator()
    assert not s.state(17)["requested"] and s.state(17)["direction"] == "input"
    assert s.state(27)["requested"] and s.level(27) == 1
    assert GPIO.getmode() == GPIO.BCM
    GPIO.cleanup([27, 22])  # 22 was never set up: ignored


def test_cleanup_with_nothing_set_up_warns(sim):
    with pytest.warns(RuntimeWarning, match="nothing to clean up"):
        GPIO.cleanup()


def test_cleanup_releases_even_if_reconfigure_fails(sim, monkeypatch):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup([17, 27], GPIO.OUT)
    handle = GPIO._state._channels[11].handle

    def boom(*a, **k):
        raise GPIO.GPIOError("driver error")

    monkeypatch.setattr(handle, "reconfigure", boom)
    with pytest.raises(GPIO.GPIOError, match="driver error"):
        GPIO.cleanup()
    s = GPIO.simulator()
    assert not s.state(17)["requested"] and not s.state(27)["requested"]


def test_setup_after_cleanup(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(17, GPIO.OUT)
    GPIO.cleanup()
    GPIO.setmode(GPIO.BOARD)
    GPIO.setup(11, GPIO.OUT, initial=1)
    assert GPIO.input(11) == 1


# -- inspection -----------------------------------------------------------------------------


def test_gpio_function(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(17, GPIO.OUT)
    GPIO.setup(27, GPIO.IN)
    assert GPIO.gpio_function(17) == GPIO.OUT
    assert GPIO.gpio_function(27) == GPIO.IN
    assert GPIO.gpio_function(22) == GPIO.IN  # untouched pins are inputs
    GPIO.simulator().claim(2, "i2c")
    assert GPIO.gpio_function(2) == GPIO.UNKNOWN


def test_pin_info_and_active_channels(sim):
    GPIO.setmode(GPIO.BCM)
    info = GPIO.pin_info(17)
    assert info["physical"] == 11 and info["set_up"] is False
    assert info["kernel"]["used"] is False
    GPIO.setup(17, GPIO.OUT, initial=1)
    info = GPIO.pin_info(17)
    assert (info["direction"], info["value"]) == ("output", 1)
    assert GPIO.active_channels() == [
        {"physical": 11, "bcm": 17, "direction": "output", "pull": "off", "value": 1}
    ]


def test_board_info(sim):
    info = GPIO.board_info()
    assert info["backend"] == "simulation" and info["simulated"] is True
    assert info["gpio_chips"]
    assert "3.3V" in info["logic_level"]
    assert GPIO.RPI_INFO["TYPE"] == info["name"]
    assert GPIO.RPI_INFO["P1_REVISION"] == 3


def test_configure_while_in_use(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(17, GPIO.OUT)
    with pytest.raises(RuntimeError, match="cleanup"):
        GPIO.configure(board="raspberry-pi-5")


def test_configure_rejects_unknown_values(gpio):
    with pytest.raises(ValueError, match="known boards"):
        GPIO.configure(board="banana-pi")
    with pytest.raises(ValueError, match="unknown backend"):
        GPIO.configure(backend="sysfs")


# -- no silent simulation, no side effects ---------------------------------------------------


def test_unsupported_hardware_is_never_simulated(gpio):
    # Not a supported board and no simulation requested: refuse.
    GPIO.setmode(GPIO.BCM)
    with pytest.raises(GPIO.UnsupportedBoardError):
        GPIO.setup(17, GPIO.OUT)


def test_simulation_on_a_laptop_defaults_to_pi_4(gpio):
    GPIO.configure(backend="simulation")
    assert GPIO.board_info()["id"] == "raspberry-pi-4-b"


def test_simulator_needs_simulation_backend(gpio, monkeypatch):
    GPIO.configure(board="raspberry-pi-4-b", backend="gpiod")
    import FigLab.GPIO.backends as backends

    class Dummy(backends.Backend):
        name = "dummy"

        def open_line(self, *a, **k):
            raise AssertionError

        def line_info(self, *a, **k):
            raise AssertionError

    monkeypatch.setattr("FigLab.GPIO._controller.create_backend", lambda n, b: Dummy())
    with pytest.raises(RuntimeError, match="simulation backend"):
        GPIO.simulator()


def test_import_has_no_side_effects(tmp_path):
    code = (
        "import FigLab.GPIO as GPIO\n"
        "c = GPIO._state\n"
        "assert c._board is None and c._backend is None, 'detected at import'\n"
        "GPIO.setmode(GPIO.BCM)\n"
        "assert c._board is None and c._backend is None, 'detected at setmode'\n"
        "print('ok')\n"
    )
    env = {"PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "ok"


def test_setmode_and_import_touch_no_lines(gpio):
    GPIO.configure(board="orange-pi-zero-2w", backend="simulation")
    GPIO.setmode(GPIO.BCM)
    GPIO.board_info()
    GPIO.pin_info(17)
    GPIO.gpio_function(17)
    assert list(GPIO.simulator().history) == []


def test_failed_list_setup_releases_what_it_opened(sim):
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(22, GPIO.OUT, initial=1)  # set up before: must stay
    GPIO.simulator().claim(27, "someone")
    with pytest.raises(GPIO.ChannelInUseError):
        GPIO.setup([17, 22, 27], GPIO.OUT)
    s = GPIO.simulator()
    assert not s.state(17)["requested"]
    assert s.state(22)["requested"]
    assert [c["bcm"] for c in GPIO.active_channels()] == [22]
