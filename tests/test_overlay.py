"""M5 overlay: the parts that need no Tk window, no hotkey and no desktop.

Stream (Runner output -> console + status), status_from_line, ConfirmBridge
(the bar as the Runner's input_fn), restore_focus, and run_task's wiring.
"""

import io
import queue
import threading

import pytest

from pixel import overlay
from pixel.killswitch import WM_HOTKEY, handle_message
from pixel.overlay import ConfirmBridge, StatusHold, Stream, restore_focus, status_from_line


# ---------- status_from_line ----------

@pytest.mark.parametrize("line,want", [
    ("[3] action click(id=4 'OK') -> ok | 0.2 s", "step 3: click(id=4 'OK') -> ok"),
    ("[2] action finish(summary='done')", "step 2: finish(summary='done')"),
    ("[1] tree   Untitled - Notepad, 12 lines ~80 tok", "step 1: reading the window"),
    ("[1] model  prompt ~1,200 tok est | gemini 0.7 s", "step 1: asking the model"),
    ("[4] block  delete_file(...) -> blocked", "step 4: blocked delete_file(...) -> blocked"),
    ("error: kill hotkey unavailable (x)", "error: kill hotkey unavailable (x)"),
    ("[run] chain gemini-lite -> groq", None),
    ("[1] settle stable after 2 reads, 0.3 s", None),
    ("[1] model  gemini failed: rate_limit", None),
    ("  Button 'OK'", None),
])
def test_status_from_line(line, want):
    assert status_from_line(line) == want


# ---------- Stream ----------

def test_stream_hides_verbose_lines_from_console_unless_asked():
    console, seen = io.StringIO(), []
    s = Stream(console, seen.append, keep_verbose=False)
    s.write("[1] tree   x\nwarning: something\n")
    assert console.getvalue() == "warning: something\n"
    assert seen == ["[1] tree   x", "warning: something"]   # the status still sees both

    console2 = io.StringIO()
    Stream(console2, lambda _l: None, keep_verbose=True).write("[1] tree   x\n")
    assert console2.getvalue() == "[1] tree   x\n"


def test_stream_joins_lines_split_across_writes():
    seen = []
    s = Stream(io.StringIO(), seen.append, keep_verbose=True)
    s.write("[2] act")
    s.write("ion click(id=1) -> ok\n[3] tr")
    assert seen == ["[2] action click(id=1) -> ok"]


def test_take_ask_returns_the_unfinished_prompt_line():
    console = io.StringIO()
    s = Stream(console, lambda _l: None, keep_verbose=False)
    s.write("[3] action click(id=4)\n")
    s.write("step 3: click(id=4 'OK')  run? [y/N/q] ")
    assert s.take_ask() == ("step 3: click(id=4 'OK')  run? [y/N/q]", "")
    assert console.getvalue().endswith("run? [y/N/q] \n")
    assert s.take_ask() == ("", "")   # buffers were reset


def test_take_ask_includes_the_tree_for_a_tree_send_question():
    s = Stream(io.StringIO(), lambda _l: None, keep_verbose=False)
    s.write("[1] tree   Notepad\n")
    s.write(overlay.TREE_HEADER + "\n")
    s.write("Window: Untitled - Notepad (notepad.exe)\n  1 Edit 'Text editor'\n")
    s.write("send this window's tree to gemini-lite? [y/N] ")
    prompt, context = s.take_ask()
    assert prompt == "send this window's tree to gemini-lite? [y/N]"
    assert context == "Window: Untitled - Notepad (notepad.exe)\n  1 Edit 'Text editor'"


# ---------- ConfirmBridge ----------

def _bridge_with_answer(answer, restored):
    """A bridge whose 'Tk thread' answers every ask with `answer`."""
    posted = []
    err = Stream(io.StringIO(), lambda _l: None, keep_verbose=False)

    def post(ev):
        posted.append(ev)
        ev[3].put(answer)

    return ConfirmBridge(post, err, restore=lambda: restored.append(True)), err, posted


def test_bridge_posts_the_prompt_and_returns_the_answer():
    restored = []
    bridge, err, posted = _bridge_with_answer("y", restored)
    err.write("step 1: open_app(app='notepad')  run? [y/N/q] ")
    assert bridge("") == "y"
    assert posted[0][0] == "ask"
    assert posted[0][1] == "step 1: open_app(app='notepad')  run? [y/N/q]"
    assert restored == [True]   # focus is given back after every answer


def test_bridge_close_while_waiting_returns_q():
    err = Stream(io.StringIO(), lambda _l: None, keep_verbose=False)
    bridge = ConfirmBridge(lambda ev: None, err)   # nobody ever answers
    result = []
    t = threading.Thread(target=lambda: result.append(bridge("")))
    t.start()
    bridge.close()
    t.join(2)
    assert result == ["q"]


def test_bridge_after_close_returns_q_without_asking():
    posted = []
    bridge = ConfirmBridge(posted.append, Stream(io.StringIO(), lambda _l: None, False))
    bridge.close()
    assert bridge("") == "q" and posted == []


# ---------- StatusHold (the busy message, PROBLEMS.md #49) ----------

def test_status_hold_keeps_the_busy_message_then_catches_up():
    now = [100.0]
    hold = StatusHold(clock=lambda: now[0])
    assert hold.offer("step 1: reading the window")       # no hold: show at once
    hold.pin(3)
    assert not hold.offer("step 2: asking the model")     # held
    assert not hold.offer("step 2: click(id=4) -> ok")
    assert hold.release() is None                         # still held
    now[0] = 103.0
    assert hold.release() == ("step 2: click(id=4) -> ok", False)   # newest only
    assert hold.release() is None                         # nothing left
    assert hold.offer("step 3: reading the window")


def test_status_hold_keeps_a_final_status_for_release():
    now = [0.0]
    hold = StatusHold(clock=lambda: now[0])
    hold.pin(3)
    assert not hold.offer("done: typed hello", final=True)
    now[0] = 5.0
    assert hold.release() == ("done: typed hello", True)


def test_status_hold_puts_back_what_was_showing():
    now = [0.0]
    hold = StatusHold(clock=lambda: now[0])
    hold.pin(3, ("waiting for your answer in the bar", False))
    now[0] = 3.5
    assert hold.release() == ("waiting for your answer in the bar", False)


def test_status_hold_newer_status_beats_what_was_showing():
    now = [0.0]
    hold = StatusHold(clock=lambda: now[0])
    hold.pin(3, ("waiting for your answer in the bar", False))
    assert not hold.offer("continuing")
    now[0] = 3.5
    assert hold.release() == ("continuing", False)


def test_status_hold_release_without_anything_held():
    hold = StatusHold(clock=lambda: 0.0)
    assert hold.release() is None


# ---------- restore_focus ----------

def test_restore_focus():
    brought = []
    bring = lambda h: brought.append(h) or True
    alive = lambda h: h in (10, 20)
    assert restore_focus(10, bring=bring, is_window=alive)
    assert not restore_focus(0, bring=bring, is_window=alive)          # nothing recorded
    assert not restore_focus(99, bring=bring, is_window=alive)         # window closed
    assert not restore_focus(20, bring=bring, is_window=alive, own={20})   # our own bar
    assert brought == [10]
    assert not restore_focus(10, bring=lambda h: False, is_window=alive)   # Windows refused


# ---------- GlobalHotkey message handling ----------

def test_handle_message_calls_on_press_only_for_our_hotkey():
    presses = []
    assert handle_message(WM_HOTKEY, 7, 7, lambda: presses.append(1))
    assert not handle_message(WM_HOTKEY, 8, 7, lambda: presses.append(1))   # another id
    assert not handle_message(0x0100, 7, 7, lambda: presses.append(1))      # not WM_HOTKEY
    assert presses == [1]


# ---------- run_task wiring (both pixel run and the overlay use it) ----------

class _FakeKill:
    def __init__(self, hotkey):
        self.hotkey, self.error = hotkey, None
        self.event = threading.Event()
        self.stopped = False

    def start(self):
        return True

    def stop(self):
        self.stopped = True


class _FakeLog:
    closed = False

    @classmethod
    def open(cls, path, store_tree=True):
        return cls()

    def close(self):
        self.closed = True


def test_run_task_passes_overlay_io_to_the_runner(monkeypatch):
    import pixel.actionlog
    import pixel.killswitch
    import pixel.loop
    import pixel.models
    from pixel.cli import run_task

    got = {}

    class FakeRunner:
        def __init__(self, command, **kw):
            got.update(kw, command=command)

        def run(self):
            return 0

    monkeypatch.setattr(pixel.models, "from_config", lambda cfg, simulate=(): object())
    monkeypatch.setattr(pixel.killswitch, "KillSwitch", _FakeKill)
    monkeypatch.setattr(pixel.actionlog, "ActionLog", _FakeLog)
    monkeypatch.setattr(pixel.loop, "Runner", FakeRunner)
    monkeypatch.setattr(pixel.loop, "Desktop", lambda apps, dl: "desktop")

    kills = []
    inp, out, err = (lambda _p="": "y"), io.StringIO(), io.StringIO()
    assert run_task("open Notepad", verbose=True, input_fn=inp, out=out, err=err,
                    on_kill=kills.append) == 0
    assert got["command"] == "open Notepad"
    assert got["input_fn"] is inp and got["out"] is out and got["err"] is err
    assert got["verbose"] is True and got["confirm"] is True   # config.toml has confirm = true
    assert len(kills) == 1 and got["kill"] is kills[0] and kills[0].stopped


def test_run_task_rejects_bad_max_steps():
    from pixel.cli import run_task
    err = io.StringIO()
    assert run_task("x", max_steps=0, err=err) == 1
    assert "--max-steps" in err.getvalue()
