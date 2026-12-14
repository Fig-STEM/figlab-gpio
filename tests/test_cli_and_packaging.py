from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from FigLab.GPIO.__main__ import main


def test_boards(capsys):
    assert main(["boards"]) == 0
    out = capsys.readouterr().out
    assert "orange-pi-zero-2w" in out and "raspberry-pi-5" in out


def test_pins_table(capsys):
    assert main(["--board", "orange-pi-zero-2w", "pins"]) == 0
    out = capsys.readouterr().out
    assert "BCM 17 PH2" in out and " 11 | 12 " in out


def test_pins_json(capsys):
    assert main(["--board", "orange-pi-4-pro", "--json", "pins"]) == 0
    pins = json.loads(capsys.readouterr().out)
    assert len(pins) == 40
    assert pins[10] == {"physical": 11, "kind": "gpio", "bcm": 17, "chip": "7025000.pinctrl",
                        "line": 9, "soc_name": "PL9", "functions": [], "notes": None,
                        "held_high": False}


def test_info_simulated(capsys):
    assert main(["--board", "raspberry-pi-5", "--backend", "simulation", "--json", "info"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["id"] == "raspberry-pi-5" and info["simulated"] is True


def test_check_simulated(capsys):
    assert main(["--board", "raspberry-pi-4-b", "--backend", "simulation", "check"]) == 0
    out = capsys.readouterr().out
    assert out.count("free") == 28


def test_check_without_permission_says_so_once(capsys, monkeypatch):
    from FigLab.GPIO.backends.simulation import SimulationBackend
    from FigLab.GPIO.exceptions import GPIOPermissionError

    def denied(self, chip, line):
        raise GPIOPermissionError("/dev/gpiochip0")

    monkeypatch.setattr(SimulationBackend, "line_info", denied)
    assert main(["--board", "raspberry-pi-4-b", "--backend", "simulation", "check"]) == 1
    out = capsys.readouterr().out
    assert out.count("No permission") == 1 and "gpio' group" in out


def test_unsupported_board_exit_code(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr("FigLab.GPIO.__main__.Controller",
                        lambda: __import__("FigLab.GPIO._controller", fromlist=["x"])
                        .Controller(root=str(tmp_path), env={}))
    assert main(["info"]) == 2
    assert "doesn't support this board" in capsys.readouterr().err


def test_figlab_is_a_namespace_package_and_coexists_with_others(tmp_path):
    # Another FigLab.* package installed in a different directory must not hide
    # FigLab.GPIO.
    other = tmp_path / "other-site" / "FigLab"
    other.mkdir(parents=True)
    (other / "Other.py").write_text("VALUE = 42\n")
    code = (
        "import FigLab, FigLab.GPIO, FigLab.Other\n"
        "assert not hasattr(FigLab, '__file__') or FigLab.__file__ is None\n"
        "print(FigLab.Other.VALUE, FigLab.GPIO.BCM)\n"
    )
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(tmp_path / "other-site")}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["42", "11"]


def test_source_tree_has_no_figlab_init():
    src = Path(__file__).resolve().parents[1] / "src" / "FigLab"
    assert not (src / "__init__.py").exists()
    assert (src / "GPIO" / "py.typed").exists()
