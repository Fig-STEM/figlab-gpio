from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_pin_tables_are_up_to_date():
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "gen_pin_tables.py"), "--check"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_examples_run_in_simulation():
    env = {"PATH": "/usr/bin:/bin", "FIGLAB_GPIO_BACKEND": "simulation",
           "FIGLAB_EXAMPLE_SECONDS": "0.3"}
    for example in sorted((ROOT / "examples").glob("*.py")):
        out = subprocess.run([sys.executable, str(example)], capture_output=True, text=True,
                             env=env, timeout=30)
        assert out.returncode == 0, f"{example.name}: {out.stderr}"
