import argparse
import io
import json
import tomllib
from types import SimpleNamespace

import pytest

from conftest import agent, repo
from orberad_triage import cli, engine, rules, runtime


@pytest.fixture
def made(own_home, tmp_path, monkeypatch):
    values = {"rule": [{"name": "d", "when": {"state": "done"}, "flag": "done"}]}
    rt = runtime.for_tests(tmp_path / "orberad", values)
    path = str(repo(tmp_path, "r"))
    records = [agent("fake-1", cwd=path, state="done", name="otter"), agent("fake-2", cwd=path)]
    monkeypatch.setattr(engine.fleet, "records", lambda **kw: list(records))
    monkeypatch.setattr(engine.fleet, "snapshot", lambda: SimpleNamespace(hosts=()))
    return rt


def run(*words):
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    cli.Command.configure(parser)
    out = io.StringIO()
    return cli.Command.run(parser.parse_args(words), out), out.getvalue()


@pytest.mark.parametrize(
    ("words", "shown", "keys"),
    [
        (["flags"], "⚑ d: done", {"at", "flags", "errors"}),
        (["rules"], 'flag "done"', {"file", "rules", "errors"}),
        (["conflicts"], "one checkout, 2 agents", {"conflicts", "errors"}),
        (["worktrees"], "No worktrees.", {"worktrees", "errors"}),
        (["status"], "[conflict, flagged]", {"projects", "limits", "generated_in_s"}),
        (["digest", "--since", "3650d"], "2 agents active", {"rows", "counts", "since_s"}),
    ],
)
def test_every_command(made, words, shown, keys):
    code, text = run(*words)
    assert code == 0 and shown in text, text
    for argv in (["--json", *words], [*words, "--json"]):
        code, out = run(*argv)
        assert code == 0 and out.count("\n") == 1 and keys <= set(json.loads(out))


def test_the_example_is_a_rules_file(made):
    code, text = run("rules", "--example")
    assert code == 0 and text.startswith("# ")
    assert len(rules.compile_rules(tomllib.loads(text)["rule"], "x")) == 3


def test_invalid_rules_and_since_exit_2(made, capsys):
    path = rules.rules_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[[rule]]\nname="x"\nwhen={gitdirty=true}\nflag="f"\n')
    for words in (["flags"], ["rules"]):
        assert run(*words)[0] == 2
        assert "unknown predicate 'gitdirty'" in capsys.readouterr().err
    assert run("conflicts")[0] == 0
    assert run("digest", "--since", "5x")[0] == 2
    assert "duration must look like" in capsys.readouterr().err
