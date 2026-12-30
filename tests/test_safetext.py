from orberad_triage.safetext import ago, clean, home_path, scrub


def test_hostile_text_is_made_plain():
    hostile = "a\x1b[31mred\x1b[0m\x07\r\nb\u202egnp\ud800\x9b2J\tc"
    assert clean(hostile) == "ared bgnp2J c"
    assert scrub({hostile: [hostile, 3, None]}) == {"ared bgnp2J c": ["ared bgnp2J c", 3, None]}


def test_cap():
    assert clean("abcdef", 4) == "abc…"
    assert clean("abcd", 4) == "abcd"
    assert clean(None) == ""


def test_home_path(monkeypatch):
    monkeypatch.setenv("HOME", "/tmp/h")
    assert home_path("/tmp/h/src/app") == "~/src/app"
    assert home_path("/tmp/hh") == "/tmp/hh"


def test_ago():
    assert [ago(-5), ago(59), ago(3599), ago(3600), ago(172800)] == ["0m", "0m", "59m", "1h", "2d"]
