"""wait_for_download against a temp folder, with a fake clock."""

import os

from pixel.bridge.downloads import wait_for_download


class Clock:
    """Fake time; `hooks` run when the clock reaches a time (to simulate Chrome)."""

    def __init__(self, t=1000.0):
        self.t = t
        self.hooks = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s
        for when, fn in list(self.hooks):
            if self.t >= when:
                self.hooks.remove((when, fn))
                fn()


def touch(path, data=b"x", t=None):
    path.write_bytes(data)
    if t is not None:
        os.utime(path, (t, t))


def test_old_files_and_partials_are_ignored_then_rename_is_found(tmp_path):
    clock = Clock(t=2_000_000_000.0)
    touch(tmp_path / "old.pdf", t=1_000_000_000)        # before the run started
    part = tmp_path / "a1.pdf.crdownload"
    touch(part, b"half")

    def finish():
        part.rename(tmp_path / "a1.pdf")
        os.utime(tmp_path / "a1.pdf", (clock.t, clock.t))

    clock.hooks.append((clock.t + 2, finish))
    seen = set()
    r = wait_for_download(tmp_path, since=clock.t - 1, timeout=10, seen=seen,
                          clock=clock, sleep=clock.sleep)
    assert r["ok"] and r["name"] == "a1.pdf" and r["bytes"] == 4
    assert r["path"] in seen


def test_waits_until_the_size_stops_changing(tmp_path):
    clock = Clock(t=2_000_000_000.0)
    f = tmp_path / "big.zip"
    touch(f, b"1", t=clock.t)
    clock.hooks.append((clock.t + 0.4, lambda: touch(f, b"12345", t=clock.t)))
    r = wait_for_download(tmp_path, since=clock.t - 1, timeout=10, clock=clock, sleep=clock.sleep)
    assert r["ok"] and r["bytes"] == 5


def test_each_file_is_reported_once(tmp_path):
    clock = Clock(t=2_000_000_000.0)
    touch(tmp_path / "a.pdf", t=clock.t)
    seen = set()
    first = wait_for_download(tmp_path, since=clock.t - 1, timeout=5, seen=seen,
                              clock=clock, sleep=clock.sleep)
    again = wait_for_download(tmp_path, since=clock.t - 10, timeout=2, seen=seen,
                              clock=clock, sleep=clock.sleep)
    assert first["ok"] and not again["ok"] and "within 2 s" in again["error"]


def test_timeout_and_stop_and_missing_folder(tmp_path):
    clock = Clock()
    r = wait_for_download(tmp_path, since=clock.t, timeout=3, clock=clock, sleep=clock.sleep)
    assert not r["ok"] and "within 3 s" in r["error"]
    r = wait_for_download(tmp_path, since=clock.t, timeout=30, should_stop=lambda: True,
                          clock=clock, sleep=clock.sleep)
    assert not r["ok"] and "stopped" in r["error"]
    r = wait_for_download(tmp_path / "nope", since=0, timeout=1)
    assert not r["ok"] and "does not exist" in r["error"]


def test_never_deletes_or_moves_anything(tmp_path):
    clock = Clock(t=2_000_000_000.0)
    touch(tmp_path / "keep.crdownload", t=clock.t)
    touch(tmp_path / "done.txt", t=clock.t)
    wait_for_download(tmp_path, since=clock.t - 1, timeout=2, clock=clock, sleep=clock.sleep)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["done.txt", "keep.crdownload"]
