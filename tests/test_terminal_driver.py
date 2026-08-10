import os

import pytest


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows terminal driver only")

if os.name == "nt":
    from devagent.terminal_driver import ReducedMouseWindowsDriver


def test_reduced_mouse_driver_keeps_wheel_without_motion_tracking() -> None:
    emitted: list[str] = []
    driver = object.__new__(ReducedMouseWindowsDriver)
    driver._mouse = True
    driver.write = emitted.append
    driver.flush = lambda: None

    driver._enable_mouse_support()

    assert emitted == ["\x1b[?1000h", "\x1b[?1006h"]
    assert all("1003h" not in sequence for sequence in emitted)


def test_reduced_mouse_driver_clears_all_known_mouse_modes() -> None:
    emitted: list[str] = []
    driver = object.__new__(ReducedMouseWindowsDriver)
    driver._mouse = True
    driver.write = emitted.append
    driver.flush = lambda: None

    driver._disable_mouse_support()

    assert "\x1b[?1003l" in emitted
    assert "\x1b[?1006l" in emitted
