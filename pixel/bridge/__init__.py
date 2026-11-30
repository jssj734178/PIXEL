"""Bridge: accessibility tree reads and actions (M1 tools, scroll and read_text in M2,
get_page_text and wait_for_download in M4)."""

from pixel.bridge.actions import (
    click_element,
    get_focused_window,
    get_page_text,
    get_ui_tree,
    open_app,
    read_text,
    scroll,
    send_keys,
    type_text,
)
from pixel.bridge.downloads import wait_for_download

__all__ = [
    "click_element",
    "get_focused_window",
    "get_page_text",
    "get_ui_tree",
    "open_app",
    "read_text",
    "scroll",
    "send_keys",
    "type_text",
    "wait_for_download",
]
