"""Kill hotkey parsing and `pixel run` argument parsing. Registers nothing."""

import pytest

from pixel.cli import build_parser
from pixel.killswitch import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, parse_hotkey


def test_parse_default_hotkey():
    assert parse_hotkey("ctrl+alt+q") == (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("Q"))


@pytest.mark.parametrize("bad", ["q", "ctrl+alt+", "win+q", "ctrl+alt+enter"])
def test_bad_hotkeys_rejected(bad):
    with pytest.raises(ValueError):
        parse_hotkey(bad)


def test_parse_overlay_hotkey_space():
    assert parse_hotkey("ctrl+alt+space", "overlay hotkey") == (
        MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, 0x20)


def test_hotkey_errors_name_the_setting():
    with pytest.raises(ValueError, match="overlay hotkey"):
        parse_hotkey("space", "overlay hotkey")
    with pytest.raises(ValueError, match="kill hotkey"):
        parse_hotkey("win+q")


def test_overlay_args():
    a = build_parser().parse_args(["overlay", "-v", "--max-steps", "5"])
    assert a.verbose and a.max_steps == 5 and not a.no_confirm


def test_run_args():
    a = build_parser().parse_args(["run", "open Notepad and type hello", "-v",
                                   "--no-confirm", "--max-steps", "2"])
    assert a.command == "open Notepad and type hello"
    assert a.verbose and a.no_confirm and a.max_steps == 2 and not a.show_prompt


def test_run_defaults_to_confirm():
    a = build_parser().parse_args(["run", "x"])
    assert not a.no_confirm and a.max_steps is None
