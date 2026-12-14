from __future__ import annotations

import pytest

from fakes import write_device_tree
from FigLab.GPIO.detect import detect_board, read_device_tree
from FigLab.GPIO.exceptions import UnsupportedBoardError

# Real compatible/model strings (kernel device trees and a booted Zero 2W).
CASES = [
    (["raspberrypi,3-model-b", "brcm,bcm2837"], "Raspberry Pi 3 Model B Rev 1.2",
     "raspberry-pi-3-b"),
    (["raspberrypi,3-model-b-plus", "brcm,bcm2837"], "Raspberry Pi 3 Model B Plus Rev 1.3",
     "raspberry-pi-3-b-plus"),
    (["raspberrypi,3-model-a-plus", "brcm,bcm2837"], "Raspberry Pi 3 Model A Plus Rev 1.0",
     "raspberry-pi-3-a-plus"),
    (["raspberrypi,model-zero-2-w", "brcm,bcm2837"], "Raspberry Pi Zero 2 W Rev 1.0",
     "raspberry-pi-zero-2-w"),
    (["raspberrypi,4-model-b", "brcm,bcm2711"], "Raspberry Pi 4 Model B Rev 1.5",
     "raspberry-pi-4-b"),
    (["raspberrypi,400", "brcm,bcm2711"], "Raspberry Pi 400 Rev 1.0", "raspberry-pi-400"),
    (["raspberrypi,5-model-b", "brcm,bcm2712"], "Raspberry Pi 5 Model B Rev 1.0",
     "raspberry-pi-5"),
    (["raspberrypi,500", "brcm,bcm2712"], "Raspberry Pi 500 Rev 1.0", "raspberry-pi-500"),
    (["xunlong,orangepi-zero2w", "allwinner,sun50i-h618"], "OrangePi Zero 2W",
     "orange-pi-zero-2w"),
    (["xunlong,orangepi-4-pro", "arm,sun60iw2p1"], "Orange Pi 4 Pro", "orange-pi-4-pro"),
]


@pytest.mark.parametrize("compat, model, board_id", CASES, ids=[c[2] for c in CASES])
def test_detects_each_board(tmp_path, compat, model, board_id):
    root = write_device_tree(tmp_path, compat, model)
    assert detect_board(str(root), env={}).id == board_id


def test_reads_model_and_compatibles(tmp_path):
    root = write_device_tree(tmp_path, ["xunlong,orangepi-zero2w", "allwinner,sun50i-h618"],
                             "OrangePi Zero 2W")
    info = read_device_tree(str(root))
    assert info.model == "OrangePi Zero 2W"
    assert info.compatibles == ("xunlong,orangepi-zero2w", "allwinner,sun50i-h618")


def test_falls_back_to_sysfs_device_tree(tmp_path):
    root = write_device_tree(tmp_path, ["raspberrypi,5-model-b", "brcm,bcm2712"],
                             subdir="sys/firmware/devicetree/base")
    assert detect_board(str(root), env={}).id == "raspberry-pi-5"


def test_soc_alone_does_not_match(tmp_path):
    # Another H618 board (e.g. Orange Pi Zero 3) has a different header wiring.
    root = write_device_tree(tmp_path, ["xunlong,orangepi-zero3", "allwinner,sun50i-h618"],
                             "OrangePi Zero3")
    with pytest.raises(UnsupportedBoardError) as e:
        detect_board(str(root), env={})
    assert "OrangePi Zero3" in str(e.value)
    assert "orange-pi-zero-2w" in str(e.value)
    assert e.value.compatibles == ("xunlong,orangepi-zero3", "allwinner,sun50i-h618")


def test_no_device_tree(tmp_path):
    with pytest.raises(UnsupportedBoardError, match="no device tree"):
        detect_board(str(tmp_path), env={})


def test_env_override(tmp_path):
    root = write_device_tree(tmp_path, ["raspberrypi,4-model-b", "brcm,bcm2711"])
    env = {"FIGLAB_GPIO_BOARD": "orange-pi-zero-2w"}
    assert detect_board(str(root), env=env).id == "orange-pi-zero-2w"


def test_bad_env_override(tmp_path):
    with pytest.raises(UnsupportedBoardError, match="FIGLAB_GPIO_BOARD=nope"):
        detect_board(str(tmp_path), env={"FIGLAB_GPIO_BOARD": "nope"})
