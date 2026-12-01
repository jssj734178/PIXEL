"""Global hotkeys: the kill hotkey (default Ctrl+Alt+Q) and, from M5, the overlay hotkey.

A daemon thread registers the hotkey with Win32 RegisterHotKey and runs a
message loop; each press calls `on_press` on that thread. KillSwitch's
on_press sets a threading.Event the loop checks often. A hotkey only signals
this process. It sends nothing and reads no other input.

Why a separate thread: RegisterHotKey delivers WM_HOTKEY messages to the
thread that registered it, and that thread must sit in GetMessageW waiting for
them. The main thread is busy (running the task, or the overlay's Tk loop), so
a background thread does the waiting and just calls on_press.
"""

from __future__ import annotations

import ctypes
import itertools
import threading
from ctypes import wintypes
from typing import Callable

# Win32 constants (from WinUser.h).
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
_IDS = itertools.count(0x5149)   # a distinct hotkey id per instance (any value 0..0xBFFF)

# Names allowed in hotkey settings -> Win32 modifier flags / virtual-key codes.
_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT}
_VKS = {**{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},   # VK for A-Z, 0-9 = ASCII
        **{f"f{i}": 0x6F + i for i in range(1, 13)}, "pause": 0x13, "esc": 0x1B,  # F1 = 0x70
        "space": 0x20}


def parse_hotkey(text: str, what: str = "kill hotkey") -> tuple[int, int]:
    """'ctrl+alt+q' -> (modifiers, virtual key). Needs at least one modifier.

    MOD_NOREPEAT is always added so holding the keys down fires only once.
    `what` names the setting in error messages. Raises ValueError for anything unsupported.
    """
    *mods, key = text.strip().lower().split("+")   # last part is the key, the rest modifiers
    if not mods:
        raise ValueError(f"{what} '{text}' needs a modifier (ctrl, alt, shift)")
    flags = 0
    for m in mods:
        if m not in _MODS:
            raise ValueError(f"unknown modifier '{m}' in {what} '{text}'")
        flags |= _MODS[m]
    if key not in _VKS:
        raise ValueError(f"unsupported key '{key}' in {what} '{text}'")
    return flags | MOD_NOREPEAT, _VKS[key]


def handle_message(message: int, wparam: int, hotkey_id: int,
                   on_press: Callable[[], None]) -> bool:
    """One message from the queue: call on_press if it is our WM_HOTKEY. True if it was."""
    if message == WM_HOTKEY and wparam == hotkey_id:
        on_press()
        return True
    return False


class GlobalHotkey:
    """Owns one hotkey thread. Usage: start(), each press calls on_press(), stop().

    on_press runs on the hotkey thread, so it must be quick and thread-safe
    (set an Event, put something on a queue).
    """

    def __init__(self, hotkey: str, on_press: Callable[[], None], what: str = "hotkey"):
        self.hotkey = hotkey
        self.on_press = on_press
        self.what = what                    # "kill hotkey" / "overlay hotkey", for messages
        self.registered = False             # True once Windows accepted the hotkey
        self.error: str | None = None       # why start() failed, for the CLI to print
        self._id = next(_IDS)               # distinct per instance, so two hotkeys never clash
        self._thread: threading.Thread | None = None
        self._thread_id = 0                 # Win32 thread id, needed to post WM_QUIT
        self._ready = threading.Event()     # set when registration succeeded or failed

    def start(self) -> bool:
        """Register the hotkey. Returns False (with .error) if it is unavailable."""
        try:
            self._mods, self._vk = parse_hotkey(self.hotkey, self.what)
        except ValueError as exc:
            self.error = str(exc)
            return False
        name = "pixel-" + self.what.replace(" ", "-")
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()
        self._ready.wait(2)   # wait (at most 2 s) for _run to report success or failure
        return self.registered

    def _run(self) -> None:
        """Thread body: register the hotkey, then pump messages until WM_QUIT."""
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32")
        self._thread_id = kernel32.GetCurrentThreadId()
        # hwnd=None ties the hotkey to this thread's message queue.
        if not user32.RegisterHotKey(None, self._id, self._mods, self._vk):
            err = ctypes.get_last_error()
            self.error = (f"could not register {self.hotkey} (Windows error {err}; "
                          "another app may already use it)")
            self._ready.set()
            return
        self.registered = True
        self._ready.set()
        msg = wintypes.MSG()
        try:
            # GetMessageW blocks until a message arrives; it returns 0 on WM_QUIT.
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                handle_message(msg.message, msg.wParam, self._id, self.on_press)
        finally:
            user32.UnregisterHotKey(None, self._id)   # free the key for other apps

    def stop(self) -> None:
        """Ask the hotkey thread to exit (posts WM_QUIT) and wait briefly for it."""
        if self._thread and self._thread.is_alive() and self._thread_id:
            ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(1)


class KillSwitch(GlobalHotkey):
    """The kill hotkey. Usage: start(), poll is_set() during the run, stop().

    `event` is public so the loop can wait on it (event.wait(timeout)) instead
    of sleeping, which makes a press take effect immediately.
    """

    def __init__(self, hotkey: str = "ctrl+alt+q"):
        self.event = threading.Event()      # set when the hotkey is pressed
        super().__init__(hotkey, self.event.set, what="kill hotkey")

    def is_set(self) -> bool:
        """True once the hotkey has been pressed."""
        return self.event.is_set()
