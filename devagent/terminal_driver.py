"""Terminal driver compatibility helpers."""

from __future__ import annotations

from textual.drivers.windows_driver import WindowsDriver


class ReducedMouseWindowsDriver(WindowsDriver):
    """Windows driver with click/wheel reporting but no motion tracking.

    Textual normally enables DECSET 1003 (all mouse motion). Some VS Code
    ConPTY combinations echo that high-volume SGR stream into the terminal.
    DECSET 1000 plus SGR 1006 is sufficient for button and wheel events.
    """

    def _enable_mouse_support(self) -> None:
        if not self._mouse:
            return
        self.write("\x1b[?1000h")
        self.write("\x1b[?1006h")
        self.flush()

    def _disable_mouse_support(self) -> None:
        if not self._mouse:
            return
        # Disable both the reduced set and every mode older DevAgent runs may
        # have left enabled after an abnormal shutdown.
        for mode in (1000, 1002, 1003, 1006, 1015, 1016):
            self.write(f"\x1b[?{mode}l")
        self.flush()
