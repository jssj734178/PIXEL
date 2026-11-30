"""M4 loop behavior in Chrome: PID-scoped reads, page text, downloads, course notes.

Fake desktop and scripted model only. No UIA, CDP or network.
"""

import io

from pixel.loop import Runner
from pixel.tools import menu

from test_loop import RUN_CFG, Clock, FakeModel, call

APPS = {"notepad": {"exe": "notepad.exe", "process": "notepad.exe"},
        "chrome": {"exe": "chrome.exe", "process": "chrome.exe", "cdp_port": 9222}}
CFG = {**RUN_CFG, "cloud_apps": ["notepad", "chrome"], "page_wait": 8.0}
MINE = {"title": "Inbox - Chrome", "process": "chrome.exe", "pid": 6, "handle": 20}     # yours
PIXELS = {"title": "Course home - Chrome", "process": "chrome.exe", "pid": 7, "handle": 30}


class ChromeDesktop:
    """Your Chrome (pid 6) and PIXEL's Chrome (pid 7, the CDP browser)."""

    def __init__(self, elements=5, load_after=0):
        self.open = False
        self.fg = dict(MINE)
        self.elements = elements
        self.load_after = load_after   # reads of PIXEL's window before the page shows up
        self.page_reads = 0
        self.reads, self.acts = [], []

    def foreground(self):
        return dict(self.fg)

    def find_app(self, app):
        return dict(PIXELS) if app == "chrome" and self.open else None

    def owner_pid(self, app):
        return (7 if self.open else 0) if app == "chrome" else None

    def is_window(self, handle):
        return handle == 30 and self.open

    def read(self, handle):
        self.reads.append(handle)
        info = MINE if handle == 20 else PIXELS
        text = f"Window: {info['title']} (chrome.exe)\n[1] Link \"Content\""
        labels = {1: "Link 'Content'"}
        if handle == 30:
            self.page_reads += 1
        if handle == 20 or self.page_reads > self.load_after:   # the web page is in the tree
            text += '\n[2] Document "Course home"'
            labels[2] = "Document 'Course home'"
        return {"ok": True, "window": dict(info), "text": text, "raw_nodes": 40, "lines": 2,
                "elements": self.elements, "tokens": 20, "labels": labels}

    def bring_to_front(self, handle):
        return True

    def act(self, name, args, should_stop=None):
        self.acts.append((name, args))
        if name == "open_app":
            self.open = True
            self.fg = dict(PIXELS)
            return {"ok": True, "action": "launched", "window": PIXELS["title"], "foreground": True}
        if name == "get_page_text":
            return {"ok": True, "source": "cdp", "text": "COMPSCI 2C03\nContent\nGrades",
                    "title": "Course home", "truncated": False}
        if name == "wait_for_download":
            return {"ok": True, "path": r"C:\dl\a1.pdf", "name": "a1.pdf", "bytes": 1234}
        return {"ok": True, "method": "invoke", "target": "Link 'Content'"}


def make(model, desktop=None, *, answers=None, confirm=False, cfg=None, notes=""):
    desktop = desktop or ChromeDesktop()
    out, err = io.StringIO(), io.StringIO()
    answers = list(answers or [])
    clock = Clock()
    r = Runner("open D2L, go to 2C03, open its content page", model=model, desktop=desktop,
               run_cfg={**CFG, **(cfg or {})}, apps=APPS, system_prompt="SYSTEM",
               confirm=confirm, input_fn=lambda _p: answers.pop(0), out=out, err=err,
               clock=clock, sleep=clock.sleep, notes=notes)
    return r, desktop, out, err


def test_new_tools_only_on_the_menu_with_chrome():
    names = [s.name for s in menu(["notepad", "chrome"])]
    assert "get_page_text" in names and "wait_for_download" in names
    assert "get_page_text" not in [s.name for s in menu(["notepad"])]


def test_your_chrome_window_in_front_is_never_read():
    model = FakeModel(call("open_app", name="chrome"), call("click_element", id=1),
                      call("finish", summary="done"))
    r, d, *_ = make(model)
    real = d.act

    def act_then_yours_in_front(name, args, should_stop=None):
        res = real(name, args, should_stop)
        d.fg = dict(MINE)      # you clicked your own Chrome after every action
        return res

    d.act = act_then_yours_in_front
    assert r.run() == 0
    assert 20 not in d.reads
    for req in model.requests:
        assert "Inbox" not in req.prompt
    assert "(the chrome window is not in front)" in model.requests[1].prompt


def test_defensive_guard_drops_a_chrome_window_of_another_process():
    r, d, *_ = make(FakeModel())
    d.open = True
    tree = r._read(20, "")
    assert "not an allowed app; not read" in tree.text and "Inbox" not in tree.text
    assert "Course home" in r._read(30, "").text


def test_page_text_goes_into_the_next_prompt_as_data_and_the_tree_is_reread():
    model = FakeModel(call("open_app", name="chrome"), call("get_page_text"),
                      call("finish", summary="done"))
    r, d, *_ = make(model)
    reads_at_act = []
    real = d.act

    def act(name, args, should_stop=None):
        reads_at_act.append(len(d.reads))
        return real(name, args, should_stop)

    d.act = act
    assert r.run() == 0
    # Nov 29 trial: reusing the tree after get_page_text kept a stale "loading" tree.
    assert len(d.reads) > reads_at_act[1]
    prompt = model.requests[2].prompt
    assert "<text_data>\nCOMPSCI 2C03\nContent\nGrades\n</text_data>" in prompt
    assert "ok: read 27 chars of page text of 'Course home' via cdp" in prompt
    assert "<text_data>" not in model.requests[1].prompt


def test_new_reads_are_asked_about_in_confirm_mode():
    model = FakeModel(call("open_app", name="chrome"), call("get_page_text"),
                      call("wait_for_download", timeout_s=30), call("finish", summary="done"))
    # answers: open_app?, send tree?, get_page_text? (declined), wait_for_download?
    r, d, _, err = make(model, confirm=True, answers=["y", "y", "n", "y"])
    assert r.run() == 0
    asked = err.getvalue()
    assert "get_page_text() (the page text goes to fake-model)  run?" in asked
    assert "wait_for_download(timeout_s=30)  run?" in asked
    assert [a[0] for a in d.acts] == ["open_app", "wait_for_download"]
    assert "user declined this action" in model.requests[2].prompt
    assert "ok: downloaded a1.pdf (1234 bytes) to C:\\dl\\a1.pdf" in model.requests[3].prompt


def test_get_page_text_refused_before_chrome_is_open():
    model = FakeModel(call("get_page_text"), call("ask_user", question="?"))
    r, d, *_ = make(model)
    assert r.run() == 2
    assert d.acts == []
    assert "get_page_text only reads Chrome" in model.requests[1].prompt


def test_settle_waits_for_the_web_page_to_appear():
    """Nov 29 trial: right after a load the tree is only Chrome's frame. Settle must not
    call that stable; it keeps reading until a Document shows up."""
    model = FakeModel(call("open_app", name="chrome"), call("finish", summary="done"))
    r, d, *_ = make(model, ChromeDesktop(load_after=4))
    r.run()
    prompt = model.requests[1].prompt
    assert 'Document "Course home"' in prompt and "still loading" not in prompt
    assert d.page_reads >= 5


def test_page_that_never_loads_gets_a_hint_after_page_wait():
    model = FakeModel(call("open_app", name="chrome"), call("finish", summary="done"))
    r, d, *_ = make(model, ChromeDesktop(load_after=10**6))
    r.run()
    assert "(the web page isn't in the tree yet; it is probably still loading." in \
        model.requests[1].prompt
    assert r.clock() >= 8.0   # kept reading for the whole page_wait


def test_course_notes_are_in_every_prompt():
    model = FakeModel(call("open_app", name="chrome"), call("finish", summary="done"))
    r, *_ = make(model, notes="- site d2l: https://d2l.example")
    r.run()
    for req in model.requests:
        assert "<course_notes>\n- site d2l: https://d2l.example\n</course_notes>" in req.prompt
    model = FakeModel(call("finish", summary="done"))
    r, *_ = make(model)
    r.run()
    assert "course_notes" not in model.requests[0].prompt


def test_closing_shortcuts_are_refused_and_do_not_end_the_run():
    model = FakeModel(call("open_app", name="chrome"), call("send_keys", keys="ctrl+w"),
                      call("send_keys", keys="alt+f4"), call("send_keys", keys="ctrl+shift+w"),
                      call("finish", summary="done"))
    r, d, *_ = make(model)
    assert r.run() == 0                     # three refusals, still not exit 5
    assert [a[0] for a in d.acts] == ["open_app"]
    assert "REFUSED (closing windows)" in model.requests[2].prompt
