"""Download detection: wait for a new, finished file in the downloads folder.

Bridge layer. Read-only: it lists the folder and checks file sizes, and never
opens, moves or deletes anything. The folder comes from [downloads] folder in
config.toml (default: your Downloads folder).

A file counts as finished when it is not a partial download (.crdownload,
.part, .tmp, .download) and its size is the same on two checks in a row.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

PARTIAL = (".crdownload", ".part", ".partial", ".tmp", ".download")
POLL = 0.5            # seconds between folder checks


def _candidates(folder: Path, since: float, seen: set[str]) -> list[Path]:
    """Files modified after `since`, not partial and not reported before, oldest first."""
    out = []
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return []
    for e in entries:
        if not e.is_file() or e.name.lower().endswith(PARTIAL) or e.name.startswith("~$"):
            continue
        if e.path in seen:
            continue
        try:
            st = e.stat()
        except OSError:
            continue
        if max(st.st_mtime, st.st_ctime) >= since:
            out.append((st.st_mtime, Path(e.path)))
    return [p for _, p in sorted(out)]


def wait_for_download(folder: str | Path, since: float, timeout: float, *,
                      seen: set[str] | None = None, should_stop=None,
                      clock=time.time, sleep=time.sleep) -> dict:
    """Wait up to `timeout` s for a finished file that appeared after `since`.

    `since` is a time.time() value (the run start). `seen` holds paths already
    reported this run, so each download is reported once; the found path is
    added to it. Returns {"ok", "path", "name", "bytes"} or {"ok": False, "error"}.
    """
    folder = Path(folder)
    if not folder.is_dir():
        return {"ok": False, "error": f"downloads folder {folder} does not exist"}
    seen = seen if seen is not None else set()
    sizes: dict[str, int] = {}
    deadline = clock() + timeout
    while True:
        for p in _candidates(folder, since, seen):
            try:
                size = p.stat().st_size
            except OSError:
                continue
            key = str(p)
            if sizes.get(key) == size:        # same size twice: finished
                seen.add(key)
                return {"ok": True, "path": key, "name": p.name, "bytes": size}
            sizes[key] = size
        if should_stop and should_stop():
            return {"ok": False, "error": "stopped while waiting for a download"}
        if clock() >= deadline:
            return {"ok": False, "error": f"no new finished download in {folder} "
                                          f"within {timeout:g} s"}
        sleep(POLL)
