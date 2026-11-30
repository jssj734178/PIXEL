"""The CDP client against fake HTTP and WebSocket transports. No Chrome."""

import json

import pytest

from pixel.bridge.cdp import PAGE_TEXT_JS, PAGE_TEXT_LIMIT, CdpClient, CdpError

VERSION = {"Browser": "Chrome/140", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/b"}
TABS = [
    {"type": "page", "title": "Background", "url": "https://a.example/",
     "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/1"},
    {"type": "service_worker", "url": "https://a.example/sw.js",
     "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/sw"},
    {"type": "page", "title": "DevTools", "url": "devtools://devtools/x",
     "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/dt"},
    {"type": "page", "title": "Course home", "url": "https://d2l.example/home",
     "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/2"},
]


class FakeWS:
    """Answers one CDP request with a canned reply, after an unrelated event."""

    def __init__(self, server, url):
        self.server, self.url, self.sent = server, url, []

    def send(self, data):
        self.sent.append(json.loads(data))
        self.server.calls.append((self.url, self.sent[-1]))

    def recv(self):
        if not getattr(self, "_event_sent", False):
            self._event_sent = True
            return json.dumps({"method": "Runtime.consoleAPICalled", "params": {}})
        return json.dumps({"id": self.sent[-1]["id"], **self.server.replies[self.url]})

    def close(self):
        self.server.closed += 1


class FakeChrome:
    def __init__(self, http=None, replies=None, up=True):
        self.http = http or {"/json/version": VERSION, "/json/list": TABS}
        self.replies = replies or {}
        self.up = up
        self.calls, self.closed, self.urls = [], 0, []

    def http_get(self, url, timeout):
        self.urls.append(url)
        if not self.up:
            raise ConnectionRefusedError("refused")
        return json.dumps(self.http[url.split("9222", 1)[1]])

    def ws_connect(self, url, timeout):
        if not self.up:
            raise ConnectionRefusedError("refused")
        return FakeWS(self, url)

    def client(self):
        return CdpClient(9222, http_get=self.http_get, ws_connect=self.ws_connect)


def text_reply(value):
    return {"result": {"result": {"type": "string" if value is not None else "object",
                                  "value": value}}}


def test_only_talks_to_localhost():
    c = FakeChrome()
    c.client().available()
    assert c.urls == ["http://127.0.0.1:9222/json/version"]


def test_pages_skips_non_pages_and_devtools():
    pages = FakeChrome().client().pages()
    assert [p["title"] for p in pages] == ["Background", "Course home"]


def test_page_text_returns_the_visible_tab_using_the_fixed_expression():
    c = FakeChrome(replies={
        "ws://127.0.0.1:9222/devtools/page/1": text_reply(None),          # hidden tab
        "ws://127.0.0.1:9222/devtools/page/2": text_reply("Welcome   \n\n\n\nCOMPSCI 2C03\n"),
    })
    r = c.client().page_text()
    assert r == {"text": "Welcome\n\nCOMPSCI 2C03", "title": "Course home",
                 "url": "https://d2l.example/home", "truncated": False}
    for _url, msg in c.calls:
        assert msg["method"] == "Runtime.evaluate"
        assert msg["params"]["expression"] == PAGE_TEXT_JS
    assert c.closed == 2   # each socket closed


def test_page_text_is_capped():
    big = "x" * (PAGE_TEXT_LIMIT + 1)
    c = FakeChrome(replies={"ws://127.0.0.1:9222/devtools/page/1": text_reply(big)})
    r = c.client().page_text()
    assert len(r["text"]) == PAGE_TEXT_LIMIT and r["truncated"]


def test_no_visible_tab_is_an_error():
    c = FakeChrome(replies={"ws://127.0.0.1:9222/devtools/page/1": text_reply(None),
                            "ws://127.0.0.1:9222/devtools/page/2": text_reply(None)})
    with pytest.raises(CdpError, match="no visible tab"):
        c.client().page_text()


def test_browser_pid_from_process_info():
    c = FakeChrome(replies={VERSION["webSocketDebuggerUrl"]: {"result": {"processInfo": [
        {"type": "renderer", "id": 11}, {"type": "browser", "id": 4242}]}}})
    assert c.client().browser_pid() == 4242
    assert c.calls[0][1]["method"] == "SystemInfo.getProcessInfo"


def test_cdp_errors_become_cdp_error():
    c = FakeChrome(replies={VERSION["webSocketDebuggerUrl"]: {"error": {"message": "nope"}}})
    with pytest.raises(CdpError, match="nope"):
        c.client().browser_pid()


def test_unavailable_port():
    c = FakeChrome(up=False)
    assert c.client().available() is False
    with pytest.raises(CdpError, match="CDP unavailable"):
        c.client().page_text()


def test_refuses_any_other_method_or_expression():
    client = FakeChrome().client()
    with pytest.raises(CdpError, match="not allowed"):
        client._call("ws://127.0.0.1:9222/devtools/page/1", "Network.getCookies")
    with pytest.raises(CdpError, match="fixed page-text expression"):
        client._call("ws://127.0.0.1:9222/devtools/page/1", "Runtime.evaluate",
                     {"expression": "document.cookie"})
