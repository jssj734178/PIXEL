"""A tiny Chrome DevTools Protocol (CDP) client for PIXEL's own Chrome profile.

Bridge layer. Used only when [apps.chrome] profile = "pixel", which starts
Chrome with a DevTools port on 127.0.0.1 (see config._app). Your default
Chrome profile never has a port, so this never touches it.

It can do exactly two things, and _call() refuses anything else:
- SystemInfo.getProcessInfo: the browser process ID, so PIXEL can tell its
  own Chrome windows apart from your other Chrome windows.
- Runtime.evaluate with ONE fixed expression (PAGE_TEXT_JS): the visible
  tab's text. The model never supplies code, and page content can't change
  what runs. No cookies, storage, network or navigation methods are used.

Transports are injectable (http_get, ws_connect), so tests need no Chrome.
"""

from __future__ import annotations

import json
import re
import urllib.request

PAGE_TEXT_LIMIT = 8000   # characters of page text returned to the loop
TIMEOUT = 3.0            # seconds for each HTTP request or WebSocket call

# The only expression ever evaluated. Returns null for a tab that isn't visible,
# so the visible tab of the window is the one read.
PAGE_TEXT_JS = ("(() => document.visibilityState !== 'visible' ? null : "
                f"(document.body ? document.body.innerText : '').slice(0, {PAGE_TEXT_LIMIT + 1}))()")
ALLOWED = {"SystemInfo.getProcessInfo", "Runtime.evaluate"}


class CdpError(Exception):
    """CDP is unreachable or answered with an error."""


def _http_get(url: str, timeout: float) -> str:
    """GET a local URL, ignoring any proxy settings (the port is on 127.0.0.1)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=timeout) as r:   # noqa: S310 - fixed http://127.0.0.1 URL
        return r.read().decode("utf-8", "replace")


def _ws_connect(url: str, timeout: float):
    """Open a WebSocket to a local CDP target.

    suppress_origin: Chrome refuses DevTools sockets that send an Origin header
    unless started with --remote-allow-origins, which we don't want to open up.
    """
    import websocket   # websocket-client
    return websocket.create_connection(url, timeout=timeout, suppress_origin=True,
                                       http_no_proxy=["127.0.0.1", "localhost"])


def _tidy(text: str) -> str:
    """Trim trailing spaces and collapse runs of blank lines."""
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class CdpClient:
    """CDP on 127.0.0.1:port. Every method raises CdpError on failure."""

    def __init__(self, port: int, *, timeout: float = TIMEOUT, http_get=_http_get,
                 ws_connect=_ws_connect):
        self.base = f"http://127.0.0.1:{int(port)}"
        self.timeout = timeout
        self.http_get = http_get
        self.ws_connect = ws_connect

    def _json(self, path: str):
        """GET base+path and parse the JSON."""
        try:
            return json.loads(self.http_get(self.base + path, self.timeout))
        except Exception as exc:  # noqa: BLE001 - connection refused, timeout, bad JSON
            raise CdpError(f"CDP unavailable on {self.base} ({exc})") from exc

    def _call(self, ws_url: str, method: str, params: dict | None = None) -> dict:
        """One request/response over a fresh WebSocket. Only ALLOWED methods,
        and Runtime.evaluate only with PAGE_TEXT_JS."""
        if method not in ALLOWED:
            raise CdpError(f"CDP method {method} is not allowed")
        params = params or {}
        if method == "Runtime.evaluate" and params.get("expression") != PAGE_TEXT_JS:
            raise CdpError("only the fixed page-text expression may be evaluated")
        try:
            ws = self.ws_connect(ws_url, self.timeout)
        except Exception as exc:  # noqa: BLE001
            raise CdpError(f"CDP unavailable ({exc})") from exc
        try:
            ws.send(json.dumps({"id": 1, "method": method, "params": params}))
            while True:   # skip event messages until our reply arrives
                msg = json.loads(ws.recv())
                if msg.get("id") == 1:
                    break
        except Exception as exc:  # noqa: BLE001
            raise CdpError(f"CDP call {method} failed ({exc})") from exc
        finally:
            try:
                ws.close()
            except Exception:  # noqa: BLE001
                pass
        if "error" in msg:
            raise CdpError(f"CDP {method}: {msg['error'].get('message', msg['error'])}")
        return msg.get("result", {})

    def available(self) -> bool:
        """True if the port answers."""
        try:
            self._json("/json/version")
            return True
        except CdpError:
            return False

    def browser_pid(self) -> int:
        """Process ID of the browser process (the one that owns Chrome's windows)."""
        ver = self._json("/json/version")
        url = ver.get("webSocketDebuggerUrl")
        if not url:
            raise CdpError("CDP gave no browser WebSocket URL")
        info = self._call(url, "SystemInfo.getProcessInfo")
        for p in info.get("processInfo", []):
            if p.get("type") == "browser":
                return int(p["id"])
        raise CdpError("CDP listed no browser process")

    def pages(self) -> list[dict]:
        """Open tabs: {"title", "url", "ws"} for each normal page target."""
        out = []
        for t in self._json("/json/list"):
            if t.get("type") != "page" or not t.get("webSocketDebuggerUrl"):
                continue
            if str(t.get("url", "")).startswith("devtools://"):
                continue
            out.append({"title": t.get("title", ""), "url": t.get("url", ""),
                        "ws": t["webSocketDebuggerUrl"]})
        return out

    def page_text(self) -> dict:
        """Text of the visible tab: {"text", "title", "url", "truncated"}."""
        pages = self.pages()
        if not pages:
            raise CdpError("no open tabs")
        for p in pages:
            res = self._call(p["ws"], "Runtime.evaluate",
                             {"expression": PAGE_TEXT_JS, "returnByValue": True})
            if res.get("exceptionDetails"):
                continue
            value = (res.get("result") or {}).get("value")
            if value is None:        # a background tab
                continue
            text = _tidy(str(value))
            return {"text": text[:PAGE_TEXT_LIMIT], "title": p["title"], "url": p["url"],
                    "truncated": len(str(value)) > PAGE_TEXT_LIMIT}
        raise CdpError("no visible tab found")
