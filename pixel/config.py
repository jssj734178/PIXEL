"""Reads config.toml from the project root.

Config layer. Every other module gets settings through the small accessor
functions at the bottom (bridge(), apps(), run(), overlay(), models(), log(), downloads(),
courses()), never by opening config.toml itself. courses() reads the separate,
gitignored courses.toml (personal notes about your courses and sites).

Each section is merged over a dict of defaults, so a missing key in
config.toml falls back to a sensible value instead of crashing. The exception
is model names: there is deliberately no default model, so they live only in
config.toml (a CLAUDE.md rule).
"""

from __future__ import annotations

import os
import tomllib
from functools import lru_cache
from pathlib import Path

# The repo folder (pixel/config.py -> pixel/ -> project root).
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.toml"
COURSES_PATH = PROJECT_ROOT / "courses.toml"

# Defaults for each [section]. A key set in config.toml overrides the one here.
_DEFAULT_BRIDGE = {"max_depth": 12, "max_elements": 120, "chars_per_token": 4}
_DEFAULT_RUN = {
    "step_cap": 15,
    "history_steps": 8,
    "max_rejected": 3,          # rejected calls in a row before the run stops
    "confirm": True,
    "cloud_apps": ["notepad"],  # the only windows whose trees may be sent to a cloud model
    "kill_hotkey": "ctrl+alt+q",
    "settle_initial": 0.2,
    "settle_interval": 0.15,
    "settle_timeout": 3.0,
    "page_wait": 8.0,           # seconds settle keeps reading a Chrome window with no page yet
}
_DEFAULT_OVERLAY = {
    "hotkey": "ctrl+alt+p",       # opens the text bar (M5); ctrl+alt+space is the Claude app's
    "status_seconds": 8,          # the status window hides this long after a run ends
}
_DEFAULT_DOWNLOADS = {"folder": r"%USERPROFILE%\Downloads", "max_wait": 60}
_DEFAULT_LOG = {
    "path": r"%LOCALAPPDATA%\pixel\pixel.db",   # outside OneDrive: it holds screen text
    "store_tree": True,
}


@lru_cache(maxsize=1)
def load() -> dict:
    """Read config.toml once per process and fill in defaults.

    Cached: later calls return the same dict, so editing config.toml takes
    effect on the next `pixel` command, not mid-run. If the file is missing,
    every section is just its defaults (and the model chain is empty).
    """
    data: dict = {}
    if CONFIG_PATH.exists():
        with CONFIG_PATH.open("rb") as f:   # tomllib needs a binary file
            data = tomllib.load(f)
    # Merge each section over its defaults (config.toml wins).
    data["bridge"] = {**_DEFAULT_BRIDGE, **data.get("bridge", {})}
    data["run"] = {**_DEFAULT_RUN, **data.get("run", {})}
    data["log"] = {**_DEFAULT_LOG, **data.get("log", {})}
    # Turn %LOCALAPPDATA% etc. into a real path.
    data["log"]["path"] = os.path.expandvars(str(data["log"]["path"]))
    data["overlay"] = {**_DEFAULT_OVERLAY, **data.get("overlay", {})}
    data["downloads"] = {**_DEFAULT_DOWNLOADS, **data.get("downloads", {})}
    data["downloads"]["folder"] = os.path.expandvars(str(data["downloads"]["folder"]))
    data["apps"] = {k: _app(v) for k, v in data.get("apps", {}).items()}
    models = data.setdefault("models", {})
    models.setdefault("chain", [])
    models.setdefault("providers", {})
    return data


def _app(spec: dict) -> dict:
    """Fill in derived fields of one [apps.*] entry.

    profile = "pixel" (Chrome): launch with a separate user-data dir and a
    DevTools port on 127.0.0.1, so PIXEL can read page text over CDP and tell
    its own Chrome windows apart from yours. This sets "args" and "cdp_port".
    profile = "default" (or no profile): no extra args and no CDP; PIXEL then
    uses only the accessibility tree.
    """
    spec = dict(spec)
    if spec.get("profile") == "pixel":
        port = int(spec.get("cdp_port", 9222))
        data_dir = os.path.expandvars(str(spec.get("user_data_dir",
                                                   r"%LOCALAPPDATA%\pixel\chrome")))
        spec["cdp_port"] = port
        spec["args"] = [f"--user-data-dir={data_dir}",
                        f"--remote-debugging-port={port}",
                        "--remote-debugging-address=127.0.0.1",
                        "--no-first-run", "--no-default-browser-check"]
    else:
        spec.pop("cdp_port", None)
        spec.setdefault("args", [])
    return spec


def bridge() -> dict:
    """[bridge]: tree depth and size limits, and the token estimate divisor."""
    return load()["bridge"]


def apps() -> dict:
    """[apps.*]: {name: {"exe", "process", "args", ["cdp_port"]}}. open_app may only use these."""
    return load()["apps"]


def run() -> dict:
    """[run]: step cap, confirm mode, cloud_apps allowlist, kill hotkey, settle timing."""
    return load()["run"]


def overlay() -> dict:
    """[overlay]: the text bar's hotkey and how long the status window stays up (M5)."""
    return load()["overlay"]


def models() -> dict:
    """{"chain": [provider names in order], "providers": {name: {model, options, ...}}}.

    There is no default model id here on purpose: model names live only in config.toml.
    """
    return load()["models"]


def log() -> dict:
    """{"path": database path with env vars expanded, "store_tree": bool}."""
    return load()["log"]


def downloads() -> dict:
    """[downloads]: {"folder": watched folder (env vars expanded), "max_wait": seconds}."""
    return load()["downloads"]


@lru_cache(maxsize=1)
def courses() -> dict:
    """courses.toml: {"notes": [str], "sites": {name: url}, "courses": {code: {"name", "hints"}}}.

    "notes" are general hints that always go into the prompt (e.g. how to get
    past a login page). The file is gitignored (it is personal);
    courses.example.toml shows the format. Missing file: everything is empty.
    """
    data: dict = {}
    if COURSES_PATH.exists():
        with COURSES_PATH.open("rb") as f:
            data = tomllib.load(f)
    notes = data.get("notes", [])
    return {"notes": [str(n) for n in notes] if isinstance(notes, list) else [str(notes)],
            "sites": dict(data.get("sites", {})), "courses": dict(data.get("courses", {}))}
