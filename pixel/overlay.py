"""pixel overlay (M5): a global hotkey opens a small text bar; each command
goes through the same pipeline as `pixel run` (cli.run_task -> loop.Runner).

Input layer only: nothing here decides or does anything on the desktop. The
safety rules, confirm mode, allowlist and step cap are all the Runner's, unchanged.

Threads (Tk is not thread-safe, so only the Tk thread touches widgets):
    hotkey thread   GlobalHotkey; a press records the window you were in and
                    puts ("hotkey", hwnd) on the event queue.
    Tk thread       the main thread. Polls the event queue every 50 ms and
                    shows/hides the input bar and the status window.
    worker thread   one long-lived thread that runs every task, and does every
                    focus change. All UI Automation (COM) happens here, so the
                    COM objects pywinauto creates always stay on one thread.

Focus, which is what M5's done-when test checks:
    - the input bar takes focus (you type into it); on submit or Esc it hides
      and the worker gives focus back to the window you were in, before the
      run starts;
    - the status window has WS_EX_NOACTIVATE and is shown with
      SW_SHOWNOACTIVATE, so it never takes focus;
    - a confirm prompt reopens the bar (it needs your keys); after you answer,
      the worker gives focus back to whatever was in front before the prompt.
"""

from __future__ import annotations

import ctypes
import queue
import re
import signal
import sys
import threading
import time
import traceback
from typing import Callable

# Lines the Runner prints with --verbose: "[run] ..." or "[3] ...".
VERBOSE_LINE = re.compile(r"^\[(run|\d+)\] ")
TREE_HEADER = "This window's tree will be sent to the model:"   # loop.Runner._approve_send

_POLL_MS = 50
BUSY_HOLD_SECONDS = 3.0   # how long the busy message stays before step updates replace it


# ---------- pure helpers (unit-tested; no Tk, no Win32) ----------

def status_from_line(line: str) -> str | None:
    """Turn one Runner verbose line into a short status-window line, or None.

    "[3] action click(id=4 'OK') -> ok | 0.2 s" -> "step 3: click(id=4 'OK') -> ok"
    "[3] tree   ..." -> "step 3: reading the window"; "[3] model  ..." -> "step 3: asking the model"
    Errors and warnings from run_task ("error: ...", "warning: ...") pass through.
    """
    if line.startswith(("error:", "warning:")):
        return line
    m = re.match(r"^\[(\d+)\] (\w+)\s+(.*)$", line)
    if not m:
        return None
    step, kind, rest = m.groups()
    if kind == "action":
        return f"step {step}: {rest.split(' | ')[0]}"
    if kind == "block":
        return f"step {step}: blocked {rest}"
    if kind == "tree":
        return f"step {step}: reading the window"
    if kind == "model" and rest.startswith("prompt"):
        return f"step {step}: asking the model"
    return None


class Stream:
    """A file-like object the Runner writes to (its `out` or `err`).

    Each complete line is copied to the console (`echo`) and handed to
    `on_line`. Verbose lines are copied only if keep_verbose: the overlay
    always runs the Runner with verbose on (the status window needs those
    lines), but the console shows them only with `pixel overlay -v`.

    A confirm prompt arrives as text with no newline, just before input_fn is
    called; take_ask() collects it (and the window tree printed before a
    tree-send question).
    """

    def __init__(self, echo, on_line: Callable[[str], None], keep_verbose: bool):
        self.echo = echo
        self.on_line = on_line
        self.keep_verbose = keep_verbose
        self._partial = ""        # text after the last newline
        self._since_ask = ""      # everything written since the last take_ask()
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        with self._lock:
            self._since_ask += text
            self._partial += text
            *lines, self._partial = self._partial.split("\n")
        for line in lines:
            if self.keep_verbose or not VERBOSE_LINE.match(line):
                self.echo.write(line + "\n")
            self.on_line(line)
        return len(text)

    def flush(self) -> None:
        self.echo.flush()

    def take_ask(self) -> tuple[str, str]:
        """(prompt, context) for the question being asked; resets the buffers.

        prompt: the unfinished last line ("step 3: click(...) run? [y/N/q] ").
        context: the window tree, if a tree-send header came before it, else "".
        """
        with self._lock:
            prompt, since = self._partial, self._since_ask
            self._partial = self._since_ask = ""
        context = ""
        if TREE_HEADER in since:
            body = since.rsplit(TREE_HEADER, 1)[1]
            context = body[: len(body) - len(prompt)].strip("\n")
        self.echo.write(prompt + "\n")
        return prompt.strip(), context


class StatusHold:
    """Keeps one status message on screen for a while (the "busy" message).

    While held, offer() stores the newest status instead of showing it;
    release() hands back that newest status once the hold is over, so the
    status window catches up with the run. Without this, the next step update
    replaced the busy message within a fraction of a second (PROBLEMS.md #49).
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.until = 0.0
        self.pending: tuple[str, bool] | None = None

    def pin(self, seconds: float, showing: tuple[str, bool] | None = None) -> None:
        """Hold for `seconds`. `showing` (what the window showed before) is
        put back by release() if no newer status arrives meanwhile."""
        self.until = self.clock() + seconds
        if self.pending is None:
            self.pending = showing

    def held(self) -> bool:
        return self.clock() < self.until

    def offer(self, text: str, final: bool = False) -> bool:
        """True: show it now. False: held; it is kept for release()."""
        if self.held():
            self.pending = (text, final)
            return False
        return True

    def release(self) -> tuple[str, bool] | None:
        """The newest held status once the hold is over, else None."""
        if self.held() or self.pending is None:
            return None
        p, self.pending = self.pending, None
        return p


class ConfirmBridge:
    """The Runner's input_fn in the overlay: asks in the bar instead of the terminal.

    Called on the worker thread. Posts ("ask", prompt, context, reply_queue) to
    the Tk thread and blocks until the bar answers ("y", "n" or "q"). close()
    (overlay shutting down) makes a waiting call return "q", which stops the run.
    `restore` runs after each answer to give focus back.
    """

    def __init__(self, post: Callable[[tuple], None], err: Stream,
                 restore: Callable[[], None] | None = None):
        self.post = post
        self.err = err
        self.restore = restore
        self._closed = threading.Event()

    def __call__(self, _prompt: str = "") -> str:
        prompt, context = self.err.take_ask()
        if self._closed.is_set():
            return "q"
        reply: queue.Queue = queue.Queue()
        self.post(("ask", prompt, context, reply))
        while True:
            try:
                ans = reply.get(timeout=0.2)
                break
            except queue.Empty:
                if self._closed.is_set():
                    return "q"
        if self.restore is not None:
            self.restore()
        return ans

    def close(self) -> None:
        self._closed.set()


def restore_focus(hwnd: int, *, bring: Callable[[int], bool],
                  is_window: Callable[[int], bool], own: set[int] = frozenset()) -> bool:
    """Give focus back to `hwnd`. False if there is none, it closed, or Windows refused.

    `own` are the overlay's own windows, never a target.
    """
    if not hwnd or hwnd in own or not is_window(hwnd):
        return False
    return bool(bring(hwnd))


# ---------- Win32 (ctypes) ----------

_user32 = ctypes.WinDLL("user32") if sys.platform == "win32" else None
GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x8, 0x80, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40


def foreground() -> int:
    """The window that has focus right now (0 if none)."""
    return int(_user32.GetForegroundWindow() or 0)


def title_of(hwnd: int) -> str:
    """A window's title, for verbose lines ('' if none)."""
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    _user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value


def describe(hwnd: int) -> str:
    """A window for -v lines: 'title' plus its handle and class, or 'gone'."""
    if not hwnd:
        return "'' (no window)"
    if not _user32.IsWindow(hwnd):
        return f"'' ({hwnd:#x}, gone)"
    cls = ctypes.create_unicode_buffer(256)
    _user32.GetClassNameW(hwnd, cls, 256)
    return f"'{title_of(hwnd)}' ({hwnd:#x}, {cls.value})"


def make_no_activate(hwnd: int) -> None:
    """Make a window one that never takes focus, stays on top, and has no taskbar button."""
    style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    _user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                           style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)


def show_no_activate(hwnd: int) -> None:
    """Show a window on top without activating it."""
    _user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    _user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                         SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)


def hide(hwnd: int) -> None:
    _user32.ShowWindow(hwnd, SW_HIDE)


def force_foreground(hwnd: int) -> bool:
    """Bring one of our own windows (the bar) to the front. True if it worked.

    Plain SetForegroundWindow normally works right after a hotkey press. If
    Windows refuses, attach to the foreground window's input thread for a
    moment, which Windows then allows.
    """
    if _user32.SetForegroundWindow(hwnd) and foreground() == hwnd:
        return True
    kernel32 = ctypes.WinDLL("kernel32")
    fg_tid = _user32.GetWindowThreadProcessId(foreground(), None)
    me = kernel32.GetCurrentThreadId()
    if fg_tid and fg_tid != me:
        _user32.AttachThreadInput(me, fg_tid, True)
        try:
            _user32.BringWindowToTop(hwnd)
            _user32.SetForegroundWindow(hwnd)
        finally:
            _user32.AttachThreadInput(me, fg_tid, False)
    return foreground() == hwnd


# ---------- worker thread ----------

class Worker(threading.Thread):
    """Runs every task and every focus change, one at a time, on one thread.

    Jobs: ("run", command, prev_hwnd), ("focus", hwnd), or None to exit.
    """

    def __init__(self, post: Callable[[tuple], None], *, no_confirm: bool,
                 max_steps: int | None, verbose: bool, own: Callable[[], set[int]]):
        super().__init__(name="pixel-overlay-worker", daemon=True)
        self.jobs: queue.Queue = queue.Queue()
        self.post = post
        self.no_confirm = no_confirm
        self.max_steps = max_steps
        self.verbose = verbose
        self.own = own                         # the overlay's own window handles
        self.kill = None                       # the active run's KillSwitch
        self.bridge: ConfirmBridge | None = None

    def v(self, msg: str) -> None:
        if self.verbose:
            print(f"[overlay] {msg}", file=sys.stderr, flush=True)

    def stop_run(self) -> None:
        """Stop the active run, if any (overlay shutting down)."""
        if self.kill is not None:
            self.kill.event.set()
        if self.bridge is not None:
            self.bridge.close()

    def focus(self, hwnd: int) -> bool:
        from pixel.bridge import actions, win
        ok = restore_focus(hwnd, bring=actions._bring_to_front, is_window=win.is_window,
                           own=self.own())
        if hwnd:
            self.v(f"focus {'restored to' if ok else 'NOT restored to'} {describe(hwnd)}")
        return ok

    def run(self) -> None:
        # Import the bridge here first: pywinauto/comtypes set up COM on the
        # thread that imports them, and every UIA call must stay on this one.
        import pixel.bridge.actions  # noqa: F401
        while True:
            job = self.jobs.get()
            if job is None:
                return
            if job[0] == "focus":
                self.focus(job[1])
            else:
                self._run_task(job[1], job[2])

    def _run_task(self, command: str, prev: int) -> None:
        from pixel import config
        from pixel.cli import run_task

        code = None
        try:
            # Re-read config.toml and courses.toml, like a fresh `pixel run` would.
            config.load.cache_clear()
            config.courses.cache_clear()
            self.focus(prev)
            out = Stream(sys.stdout, lambda line: line and self.post(("result", line)),
                         keep_verbose=True)
            err = Stream(sys.stderr, self._err_line, keep_verbose=self.verbose)
            # After each answer, focus goes back to what was in front before the question.
            self.bridge = ConfirmBridge(self._post_ask, err,
                                        restore=lambda: self.focus(self._before_ask))
            code = run_task(command, no_confirm=self.no_confirm, max_steps=self.max_steps,
                            verbose=True, input_fn=self.bridge, out=out, err=err,
                            on_kill=self._set_kill)
        except Exception as exc:  # noqa: BLE001 - report it, keep the overlay alive
            traceback.print_exc()
            self.post(("result", f"crashed: {type(exc).__name__}: {exc}"))
        finally:
            self.kill = None
            self.bridge = None
            self.post(("done", code))

    _before_ask = 0   # the window in front when the last question was posted

    def _post_ask(self, event: tuple) -> None:
        """Remember what was in front before the bar opens for a question."""
        self._before_ask = foreground()
        self.post(event)

    def _set_kill(self, kill) -> None:
        self.kill = kill

    def _err_line(self, line: str) -> None:
        s = status_from_line(line)
        if s:
            self.post(("step", s))


# ---------- Tk thread: the bar and the status window ----------

class Overlay:
    """The input bar and the status window. Only ever used on the Tk thread."""

    def __init__(self, *, status_seconds: float, kill_hotkey: str, verbose: bool, worker_args: dict):
        import tkinter as tk

        self.tk = tk
        self.events: queue.Queue = queue.Queue()
        self.status_ms = int(float(status_seconds) * 1000)
        self.kill_hotkey = kill_hotkey
        self.verbose = verbose
        self.busy = False
        self.mode = "hidden"           # "hidden" | "input" | "confirm"
        self.prev = 0                  # the window you were in when the bar opened
        self.reply: queue.Queue | None = None
        self._hide_after = None
        self._quit = False
        self.hold = StatusHold()

        self.root = tk.Tk()
        self.root.withdraw()
        self._build_bar()
        self._build_status()
        self.worker = Worker(self.events.put, own=lambda: {self.bar_hwnd, self.status_hwnd},
                             verbose=verbose, **worker_args)

    def v(self, msg: str) -> None:
        if self.verbose:
            print(f"[overlay] {msg}", file=sys.stderr, flush=True)

    # --- building ---
    def _build_bar(self) -> None:
        tk = self.tk
        bar = self.bar = tk.Toplevel(self.root)
        bar.withdraw()
        bar.overrideredirect(True)
        bar.attributes("-topmost", True)
        frame = tk.Frame(bar, bg="#1f2430", padx=12, pady=10, highlightthickness=1,
                         highlightbackground="#5c6773")
        frame.pack(fill="both", expand=True)
        self.label = tk.Label(frame, text="PIXEL", fg="#d9dce3", bg="#1f2430",
                              font=("Segoe UI", 10), anchor="w", justify="left", wraplength=620)
        self.label.pack(fill="x")
        self.entry = tk.Entry(frame, font=("Segoe UI", 13), bg="#2b3140", fg="#ffffff",
                              insertbackground="#ffffff", relief="flat")
        self.entry.pack(fill="x", pady=(6, 0), ipady=4)
        self.context = tk.Text(frame, height=12, font=("Consolas", 9), bg="#2b3140",
                               fg="#d9dce3", relief="flat", wrap="none")
        self.hint = tk.Label(frame, fg="#8a93a3", bg="#1f2430", font=("Segoe UI", 9), anchor="w")
        self.hint.pack(fill="x", pady=(6, 0))
        bar.bind("<Return>", lambda e: self._on_enter())
        bar.bind("<Escape>", lambda e: self._on_escape())
        for key, ans in (("y", "y"), ("n", "n"), ("q", "q")):
            bar.bind(f"<KeyPress-{key}>", lambda e, a=ans: self._on_answer_key(a))
            bar.bind(f"<KeyPress-{key.upper()}>", lambda e, a=ans: self._on_answer_key(a))
        bar.update_idletasks()
        self.bar_hwnd = int(bar.wm_frame(), 16)

    def _build_status(self) -> None:
        tk = self.tk
        st = self.status = tk.Toplevel(self.root)
        st.overrideredirect(True)
        st.attributes("-topmost", True)
        self.status_label = tk.Label(st, text="", fg="#d9dce3", bg="#1f2430", padx=10, pady=8,
                                     font=("Segoe UI", 9), anchor="w", justify="left",
                                     wraplength=380, highlightthickness=1,
                                     highlightbackground="#5c6773")
        self.status_label.pack(fill="both", expand=True)
        st.update_idletasks()
        self.status_hwnd = int(st.wm_frame(), 16)
        make_no_activate(self.status_hwnd)
        hide(self.status_hwnd)
        self.status_shown = False

    # --- status window ---
    def set_status(self, text: str, *, final: bool = False) -> None:
        self.status_label.config(text=text)
        st = self.status
        st.update_idletasks()
        w = max(260, min(400, st.winfo_reqwidth()))
        h = st.winfo_reqheight()
        x = st.winfo_screenwidth() - w - 16
        y = st.winfo_screenheight() - h - 64      # above the taskbar
        st.geometry(f"{w}x{h}+{x}+{y}")
        if not self.status_shown:
            before = foreground()
            show_no_activate(self.status_hwnd)
            self.status_shown = True
            after = foreground()
            self.v(f"status shown; focus {'unchanged' if after == before else 'CHANGED'} "
                   f"('{title_of(after)}')")
        if self._hide_after is not None:
            self.root.after_cancel(self._hide_after)
            self._hide_after = None
        if final:
            self._hide_after = self.root.after(self.status_ms, self.hide_status)

    def hide_status(self) -> None:
        self._hide_after = None
        hide(self.status_hwnd)
        self.status_shown = False

    # --- the bar ---
    def _place_bar(self) -> None:
        bar = self.bar
        bar.update_idletasks()
        w = 660
        h = bar.winfo_reqheight()
        x = (bar.winfo_screenwidth() - w) // 2
        bar.geometry(f"{w}x{h}+{x}+120")

    def _show_bar(self) -> None:
        self.bar.deiconify()
        self._place_bar()
        self.bar.lift()
        self.bar.focus_force()
        (self.entry if self.mode == "input" else self.bar).focus_set()
        got = force_foreground(self.bar_hwnd)
        self.v(f"bar shown ({self.mode}); {'it has focus' if got else 'it did NOT get focus'}")

    def _hide_bar(self) -> None:
        self.bar.withdraw()
        self.mode = "hidden"

    def open_input(self, prev: int) -> None:
        self.prev = prev
        self.mode = "input"
        self.label.config(text="PIXEL: what should I do?")
        self.context.pack_forget()
        self.entry.pack(fill="x", pady=(6, 0), ipady=4, before=self.hint)
        self.entry.delete(0, "end")
        self.hint.config(text=f"Enter runs it · Esc cancels · {self.kill_hotkey} stops a run")
        self.v(f"bar opened over {describe(prev)}")
        self._show_bar()

    def open_confirm(self, prompt: str, context: str, reply: queue.Queue) -> None:
        self.mode = "confirm"
        self.reply = reply
        self.label.config(text=prompt)
        self.entry.pack_forget()
        self.context.config(state="normal")
        self.context.delete("1.0", "end")
        if context:
            self.context.insert("1.0", context)
            self.context.config(state="disabled")
            self.context.pack(fill="both", expand=True, pady=(6, 0), before=self.hint)
        else:
            self.context.pack_forget()
        self.hint.config(text="Y yes · N no · Q quit the run · Esc = no")
        self._show("waiting for your answer in the bar")
        self._show_bar()

    def _on_enter(self) -> None:
        if self.mode != "input":
            return
        command = self.entry.get().strip()
        self._hide_bar()
        if not command:
            self.v("empty command; cancelled")
            self.worker.jobs.put(("focus", self.prev))
            return
        self.busy = True
        self.v(f"submit {command!r} (you were in {describe(self.prev)})")
        self.set_status(f"running: {command}")
        self.worker.jobs.put(("run", command, self.prev))

    def _on_escape(self) -> None:
        if self.mode == "input":
            self._hide_bar()
            self.v("cancelled")
            self.worker.jobs.put(("focus", self.prev))
        elif self.mode == "confirm":
            self._answer("n")

    def _on_answer_key(self, ans: str) -> None:
        if self.mode == "confirm":
            self._answer(ans)

    def _answer(self, ans: str) -> None:
        reply, self.reply = self.reply, None
        self._hide_bar()
        self.v(f"answered {ans!r}")
        self._show("continuing")
        if reply is not None:
            reply.put(ans)   # the worker gives focus back after this

    # --- event loop ---
    def _handle(self, ev: tuple) -> None:
        kind = ev[0]
        if kind == "hotkey":
            if self.busy:
                self.v(f"hotkey pressed during a run ({self.mode}): showing busy")
                self._show_busy()
                if self.mode == "confirm":
                    self._show_bar()          # a question is waiting: bring it back
            elif self.mode == "input":
                pass                          # already open
            else:
                self.open_input(ev[1])
        elif kind in ("step", "result"):
            self._show(ev[1])
        elif kind == "ask":
            self.open_confirm(ev[1], ev[2], ev[3])
        elif kind == "done":
            self.busy = False
            if self.mode == "confirm":
                self._hide_bar()
            held = self.hold.pending
            text = held[0] if held else self.status_label.cget("text")
            self._show(text, final=True)
            self.v(f"run ended (exit {ev[1]})")

    def _show_busy(self) -> None:
        """Hold the busy message on screen, then put back the newest status."""
        # A second press during the hold must not save the busy message itself.
        showing = None if self.hold.held() or not self.status_shown \
            else (self.status_label.cget("text"), False)
        self.set_status(f"busy: a run is going. {self.kill_hotkey} stops it.")
        self.hold.pin(BUSY_HOLD_SECONDS, showing)
        self.root.after(int(BUSY_HOLD_SECONDS * 1000) + 20, self._release_hold)

    def _show(self, text: str, final: bool = False) -> None:
        """Show a status, unless the busy message is being held on screen."""
        if self.hold.offer(text, final):
            self.set_status(text, final=final)

    def _release_hold(self) -> None:
        p = self.hold.release()
        if p is not None:
            self.set_status(p[0], final=p[1])

    def _poll(self) -> None:
        if self._quit:
            self._shutdown()
            return
        try:
            while True:
                self._handle(self.events.get_nowait())
        except queue.Empty:
            pass
        self.root.after(_POLL_MS, self._poll)

    def request_quit(self, *_a) -> None:
        """Ctrl+C in the console (a signal handler: only sets a flag)."""
        self._quit = True

    def _shutdown(self) -> None:
        print("stopping the overlay…", file=sys.stderr, flush=True)
        self.worker.stop_run()
        if self.reply is not None:
            self.reply.put("q")
        self.worker.jobs.put(None)
        self.worker.join(10)       # lets the run log its end and close the database
        self.root.destroy()

    def run(self) -> None:
        self.worker.start()
        self.root.after(_POLL_MS, self._poll)
        self.root.mainloop()


def main(*, no_confirm: bool = False, max_steps: int | None = None, verbose: bool = False) -> int:
    """pixel overlay: register the hotkey and run until Ctrl+C. Returns the exit code."""
    from pixel import config
    from pixel.killswitch import GlobalHotkey, parse_hotkey

    ocfg, run_cfg = config.overlay(), config.run()
    try:
        if parse_hotkey(ocfg["hotkey"], "overlay hotkey") == parse_hotkey(run_cfg["kill_hotkey"]):
            print("error: overlay.hotkey and run.kill_hotkey are the same key", file=sys.stderr)
            return 1
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if max_steps is not None and max_steps < 1:
        print("error: --max-steps must be at least 1", file=sys.stderr)
        return 1

    ov = Overlay(status_seconds=ocfg["status_seconds"], kill_hotkey=run_cfg["kill_hotkey"],
                 verbose=verbose,
                 worker_args={"no_confirm": no_confirm, "max_steps": max_steps})
    # The hotkey thread only records the window you were in and queues the press.
    hk = GlobalHotkey(ocfg["hotkey"], lambda: ov.events.put(("hotkey", foreground())),
                      what="overlay hotkey")
    if not hk.start():
        print(f"error: overlay hotkey unavailable ({hk.error})", file=sys.stderr)
        ov.root.destroy()
        return 1
    signal.signal(signal.SIGINT, ov.request_quit)
    ov.v(f"hotkey {ocfg['hotkey']} registered; bar hwnd {ov.bar_hwnd:#x}, "
         f"status hwnd {ov.status_hwnd:#x}")
    confirm = bool(run_cfg["confirm"]) and not no_confirm
    print(f"PIXEL overlay ready: {ocfg['hotkey']} opens the bar, {run_cfg['kill_hotkey']} stops "
          f"a run, Ctrl+C here quits. Confirm mode {'on' if confirm else 'off'}.",
          file=sys.stderr, flush=True)
    try:
        ov.run()
    finally:
        hk.stop()
    return 0
