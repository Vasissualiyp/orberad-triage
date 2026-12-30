import tomllib
from datetime import datetime

import pytest
from agentctl_core.model.types import Limit

from actl_triage import recview, rules, runtime
from conftest import agent

NOW = datetime.fromisoformat("2025-01-01T06:00:00+00:00").timestamp()


@pytest.mark.parametrize(
    ("given", "seconds"), [("25m", 1500), ("7h", 25200), (50, 50), ("4d", 345600), ("18s", 18)]
)
def test_durations(given, seconds):
    assert rules.duration(given) == seconds


@pytest.mark.parametrize(
    "given", [True, "x", "", "m", None, "nan", float("nan"), "inf", "-5m", -1, 10**400]
)
def test_bad_durations(given):
    with pytest.raises(rules.RuleError):
        rules.duration(given)


@pytest.mark.parametrize(
    ("raw", "words"),
    [
        ({"flag": "f", "when": {}, "colour": 1}, "unknown key 'colour'"),
        ({"flag": "f", "when": {"gitdirty": True}}, "unknown predicate 'gitdirty'"),
        ({"when": {}}, "flag text required"),
        ({"flag": "f" * 201}, "1-200"),
        ({"flag": "f", "when": {"for": "soon"}}, "bad duration"),
        ({"flag": "f", "when": {"project": 3}}, "project must be a string"),
        ({"flag": "f", "when": {"state": 3}}, "state must be"),
        ({"flag": "f", "notify": "yes"}, "notify must be"),
    ],
)
def test_refused_rules(raw, words):
    with pytest.raises(rules.RuleError) as error:
        rules.compile_rules([raw], "settings")
    assert words in str(error.value)
    assert str(error.value).startswith("settings: rule 0: ")


def test_starter_compiles():
    found = rules.compile_rules(tomllib.loads(rules.STARTER)["rule"], "x")
    assert [r["name"] for r in found] == ["idle-dirty", "stuck-working", "limit-reset"]


def test_missing_file_is_no_rules(rt):
    assert rules.load_all() == ([], [])


def test_invalid_file_names_its_path(rt):
    path = rules.rules_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[[rule]\n")
    found, errors = rules.load_all()
    assert found == []
    assert str(path) in errors[0]


def test_a_directory_as_rules_file_is_an_error(own_home, tmp_path):
    runtime.for_tests(tmp_path / "rt", {"rules_file": str(tmp_path)})
    assert "not a regular file" in rules.load_all()[1][0]


def test_settings_rules_come_first_and_names_are_unique(tmp_path, own_home):
    file = tmp_path / "r.toml"
    file.write_text('[[rule]]\nname = "b"\nflag = "from the file"\n')
    values = {"rules_file": str(file), "rule": [{"name": "a", "flag": "inline"}]}
    rt = runtime.for_tests(tmp_path / "rt", values)
    assert [r["name"] for r in rules.load_all()[0]] == ["a", "b"]
    before = rules.signature()
    file.write_text('[[rule]]\nname = "a"\nflag = "again"\n')
    assert rules.signature() != before
    assert rules.load_all() == ([], ["rule name 'a' is used twice"])
    assert rt.settings.get("rule")


def run(rec, when, fact=None):
    compiled = rules.compile_rules([{"name": "r", "when": when, "flag": "f"}], "t")
    view = recview.view(rec)
    return rules.evaluate([view], {view["ref"]: fact or {}}, NOW, compiled)


BASE = {"origin": "web", "project": "app-one", "background": "1 monitor"}


@pytest.mark.parametrize(
    ("when", "fact", "expected"),
    [
        ({"state": "working"}, {}, True),
        ({"state": ["done", "idle"]}, {}, False),
        ({"for": "6h"}, {}, True),
        ({"for": "7h"}, {}, False),
        ({"git_dirty": True}, {"dirty": True}, True),
        ({"git_dirty": False}, {"dirty": None}, False),
        ({"output_unchanged": "10m"}, {"output_unchanged_s": 601}, True),
        ({"output_unchanged": "10m"}, {"output_unchanged_s": 599}, False),
        ({"origin": "web"}, {}, True),
        ({"origin": "user"}, {}, False),
        ({"project": "app-*"}, {}, True),
        ({"project": "lib*"}, {}, False),
        ({"host": "box1"}, {}, True),
        ({"host": "box2"}, {}, False),
        ({"background": True}, {}, True),
        ({"background": False}, {}, False),
    ],
)
def test_predicates(when, fact, expected):
    assert bool(run(agent("fake-1", **BASE), when, fact)) is expected


def test_reset_passed():
    early = agent("fake-1", state="limited", limit=Limit(reset_at=NOW - 1))
    late = agent("fake-1", state="limited", limit=Limit(reset_at=NOW + 1))
    assert run(early, {"reset_passed": True})
    assert not run(late, {"reset_passed": True})
    assert run(late, {"reset_passed": False})


def test_dead_and_subagents_are_skipped_and_since_is_the_state_start():
    assert not run(agent("fake-1", state="dead"), {})
    assert not run(agent("fake-1", parent="fake-0"), {})
    flag = run(agent("fake-1"), {})["box1/fake-1"][0]
    assert flag["since"] == NOW - 6 * 3600
