"""courses.toml loading, course_notes matching, and the Chrome profile config."""

from pixel import config
from pixel.loop import course_notes

DATA = {"sites": {"d2l": "https://d2l.example"},
        "courses": {"2C03": {"name": "COMPSCI 2C03", "hints": ["Assignments are under Content"]},
                    "2DM3": {"name": "Discrete Math", "hints": ["Quizzes are under Assessments"]}}}


def test_notes_include_sites_and_only_the_named_course():
    notes = course_notes("open D2L, go to 2C03, open its content page", DATA)
    assert notes.splitlines() == [
        "- site d2l: https://d2l.example",
        "- course 2C03 (COMPSCI 2C03): Assignments are under Content",
    ]


def test_course_matches_by_name_and_case_but_not_inside_other_words():
    assert "2DM3" in course_notes("open discrete math quizzes", DATA)
    assert "2C03" in course_notes("go to 2c03", DATA)
    assert "2C03" not in course_notes("go to 12C034", DATA)


def test_no_notes_without_data():
    assert course_notes("anything", {}) == ""
    assert course_notes("anything", {"sites": {}, "courses": {}}) == ""


def test_missing_courses_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "COURSES_PATH", tmp_path / "courses.toml")
    config.courses.cache_clear()
    try:
        assert config.courses() == {"notes": [], "sites": {}, "courses": {}}
        (tmp_path / "courses.toml").write_text(
            '[sites]\nd2l = "https://d2l.example"\n[courses."2C03"]\nname = "X"\n',
            encoding="utf-8")
        config.courses.cache_clear()
        assert config.courses()["courses"]["2C03"]["name"] == "X"
    finally:
        config.courses.cache_clear()


def test_pixel_profile_gets_port_and_its_own_data_dir():
    spec = config._app({"exe": "chrome.exe", "process": "chrome.exe", "profile": "pixel",
                        "cdp_port": 9333, "user_data_dir": r"C:\x\chrome"})
    assert spec["cdp_port"] == 9333
    assert spec["args"][:3] == [r"--user-data-dir=C:\x\chrome", "--remote-debugging-port=9333",
                                "--remote-debugging-address=127.0.0.1"]


def test_default_profile_has_no_port_or_args():
    spec = config._app({"exe": "chrome.exe", "process": "chrome.exe", "profile": "default",
                        "cdp_port": 9222})
    assert "cdp_port" not in spec and spec["args"] == []


def test_general_notes_always_come_first():
    data = {**DATA, "notes": ["On the login page click 'Avenue to Learn', not 'MacID'"]}
    lines = course_notes("open my email", data).splitlines()
    assert lines[0] == "- note: On the login page click 'Avenue to Learn', not 'MacID'"
    assert lines[1] == "- site d2l: https://d2l.example"
    assert not any("course" in line for line in lines)   # no course named in the command
