"""Board definitions: the same BCM number is the same header pin everywhere,
and every line matches the vendor's own table."""

from __future__ import annotations

import pytest

from FigLab.GPIO.boards import BOARDS, PinKind, get_board
from FigLab.GPIO.boards.header import BCM_TO_PHYSICAL, PHYSICAL_TO_BCM, POWER_PINS
from FigLab.GPIO.boards.orange_pi import sunxi_global_number


@pytest.mark.parametrize("board", BOARDS, ids=lambda b: b.id)
def test_header_is_complete_and_standard(board):
    assert [p.physical for p in board.pins] == list(range(1, 41))
    for pin in board.pins:
        if pin.physical in POWER_PINS:
            assert pin.kind is POWER_PINS[pin.physical]
            assert pin.bcm is None and pin.chip is None and pin.line is None
        else:
            assert pin.kind is PinKind.GPIO
            assert pin.bcm == PHYSICAL_TO_BCM[pin.physical]
            assert pin.chip and pin.line is not None and pin.line >= 0
            assert board.by_bcm(pin.bcm) is pin


@pytest.mark.parametrize("board", BOARDS, ids=lambda b: b.id)
def test_no_two_pins_share_a_line(board):
    lines = [(p.chip, p.line) for p in board.gpio_pins()]
    assert len(lines) == len(set(lines)) == 28


@pytest.mark.parametrize("board", BOARDS, ids=lambda b: b.id)
def test_board_has_sources_and_specific_compatible(board):
    assert board.sources
    # The first compatible must be board-specific (vendor,board), not a SoC string.
    vendor = board.compatibles[0].split(",")[0]
    assert vendor in ("raspberrypi", "xunlong")


def test_common_pins_are_the_same_header_positions():
    # Commonly used BCM numbers, and where a Pi has them.
    for bcm, physical in {17: 11, 27: 13, 22: 15, 5: 29, 6: 31, 13: 33, 18: 12,
                          23: 16, 24: 18, 25: 22, 10: 19}.items():
        assert BCM_TO_PHYSICAL[bcm] == physical
        for board in BOARDS:
            assert board.by_bcm(bcm).physical == physical


@pytest.mark.parametrize(
    "board_id, chip",
    [
        ("raspberry-pi-3-b", "pinctrl-bcm2835"),
        ("raspberry-pi-3-b-plus", "pinctrl-bcm2835"),
        ("raspberry-pi-3-a-plus", "pinctrl-bcm2835"),
        ("raspberry-pi-zero-2-w", "pinctrl-bcm2835"),
        ("raspberry-pi-4-b", "pinctrl-bcm2711"),
        ("raspberry-pi-400", "pinctrl-bcm2711"),
        ("raspberry-pi-5", "pinctrl-rp1"),
        ("raspberry-pi-500", "pinctrl-rp1"),
    ],
)
def test_raspberry_pi_line_is_bcm_number(board_id, chip):
    board = get_board(board_id)
    assert board.chips == (chip,)
    for pin in board.gpio_pins():
        assert pin.line == pin.bcm
        assert pin.soc_name == f"GPIO{pin.bcm}"


# Raw WiringOP tables (orangepi-xunlong/wiringOP wiringPi/wiringPi.c), physical
# pin 1..40 -> global sunxi number (bank * 32 + pin), -1 for power/ground.
WIRINGOP_ZERO_2_W = [
    -1, -1, 264, -1, 263, -1, 269, 224, -1, 225,
    226, 257, 227, -1, 261, 270, -1, 228, 231, -1,
    232, 262, 230, 229, -1, 233, 266, 265, 256, -1,
    271, 267, 268, -1, 258, 76, 272, 260, -1, 259,
]
WIRINGOP_4_PRO = [
    -1, -1, 35, -1, 34, -1, 356, 358, -1, 359,
    361, 360, 364, -1, 329, 357, -1, 354, 130, -1,
    131, 119, 129, 140, -1, 132, 37, 36, 96, -1,
    97, 101, 98, -1, 99, 102, 100, 103, -1, 365,
]

# First global number on each controller.
CHIP_BASES = {
    "300b000.pinctrl": 0,  # H618 main controller, banks A..
    "2000000.pinctrl": 0,  # A733 main controller, banks A..K
    "7025000.pinctrl": 11 * 32,  # A733 R controller, banks L..
}


@pytest.mark.parametrize(
    "board_id, raw",
    [("orange-pi-zero-2w", WIRINGOP_ZERO_2_W), ("orange-pi-4-pro", WIRINGOP_4_PRO)],
)
def test_orange_pi_matches_wiringop(board_id, raw):
    board = get_board(board_id)
    for physical, number in enumerate(raw, start=1):
        pin = board.by_physical(physical)
        if number == -1:
            assert not pin.is_gpio
            continue
        assert sunxi_global_number(pin.soc_name) == number, physical
        assert CHIP_BASES[pin.chip] + pin.line == number, physical


def test_four_pro_r_controller_holds_bank_l():
    board = get_board("orange-pi-4-pro")
    for pin in board.gpio_pins():
        expected = "7025000.pinctrl" if pin.soc_name.startswith("PL") else "2000000.pinctrl"
        assert pin.chip == expected, pin
    assert board.by_bcm(17).chip == "7025000.pinctrl"
    assert board.by_bcm(17).line == 9  # PL9


def test_zero_2w_known_lines():
    board = get_board("orange-pi-zero-2w")
    assert (board.by_bcm(17).line, board.by_bcm(17).soc_name) == (226, "PH2")
    assert (board.by_bcm(16).line, board.by_bcm(16).soc_name) == (76, "PC12")
    assert board.by_physical(8).notes  # serial console warning


def test_sunxi_global_number():
    assert sunxi_global_number("PA0") == 0
    assert sunxi_global_number("PH2") == 226
    assert sunxi_global_number("PL13") == 365
    with pytest.raises(ValueError):
        sunxi_global_number("GPIO17")


def test_unknown_board_id():
    with pytest.raises(KeyError, match="known boards"):
        get_board("banana-pi")


def test_held_high_pins():
    """Only pins with a documented or measured board pull-up are marked."""
    def held(board_id):
        return {p.bcm for p in get_board(board_id).gpio_pins() if p.held_high}

    for pi in ("raspberry-pi-3-b", "raspberry-pi-4-b", "raspberry-pi-5"):
        assert held(pi) == {2, 3}  # the Pi's 1.8 kOhm I2C pull-ups
    # Measured on a 4 Pro with nothing connected (docs/hardware-testing.md)
    assert held("orange-pi-4-pro") == {2, 3, 7, 8, 9, 10, 11, 14, 15, 22}
    assert held("orange-pi-zero-2w") == set()
    for board_id in ("raspberry-pi-4-b", "orange-pi-4-pro"):
        for p in get_board(board_id).gpio_pins():
            assert p.held_high == bool(p.notes and "PUD_DOWN" in p.notes), p
