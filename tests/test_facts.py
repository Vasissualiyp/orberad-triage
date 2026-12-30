import pytest
from agentctl_core.agents import records
from agentctl_core.kernel.errors import Refused

from actl_triage import facts, gitrun, recview, rules
from conftest import agent, git, repo

DIRTY = rules.compile_rules([{"name": "d", "when": {"git_dirty": True}, "flag": "f"}], "t")


def view(cwd="", key="fake-1", **fields):
    return recview.view(agent(key, cwd=str(cwd), **fields))


def test_clean_dirty_and_untracked(rt, tmp_path):
    path = repo(tmp_path, "r")
    (path / "new.txt").write_text("x")
    assert facts.local_git(str(path), True)["dirty"] is False
    (path / "a.txt").write_text("two\n")
    found = facts.local_git(str(path), True)
    assert (found["dirty"], found["branch"], found["top"]) == (True, "main", str(path))


def test_worktrees_share_the_common_directory(rt, tmp_path):
    path = repo(tmp_path, "r")
    git(path, "worktree", "add", "-b", "side", str(tmp_path / "r-side"))
    one, two = facts.local_git(str(path), False), facts.local_git(str(tmp_path / "r-side"), False)
    assert one["common"] == two["common"]
    assert (two["branch"], two["top"]) == ("side", str(tmp_path / "r-side"))


def test_detached_and_unborn_and_no_repository(rt, tmp_path):
    path = repo(tmp_path, "r")
    git(path, "checkout", "--detach")
    assert facts.local_git(str(path), False)["branch"] == ""
    (tmp_path / "empty").mkdir()
    git(tmp_path / "empty", "init", "-b", "main")
    assert facts.local_git(str(tmp_path / "empty"), False)["top"] == str(tmp_path / "empty")
    assert facts.local_git(str(tmp_path), True) == {
        "top": "",
        "common": "",
        "branch": "",
        "dirty": None,
    }
    assert facts.local_git(str(tmp_path / "gone"), True)["top"] == ""


def test_a_submodule_config_runs_nothing(rt, tmp_path):
    inner, outer = repo(tmp_path, "inner"), repo(tmp_path, "outer")
    git(outer, "-c", "protocol.file.allow=always", "submodule", "add", str(inner), "sub")
    git(outer, "commit", "-m", "with a submodule")
    marker = tmp_path / "ran"
    script = tmp_path / "monitor.sh"
    script.write_text(f"#!/bin/sh\ntouch {marker}\n")
    script.chmod(0o755)
    git(outer / "sub", "config", "core.fsmonitor", str(script))
    (outer / "a.txt").write_text("changed\n")
    assert facts.local_git(str(outer), True)["dirty"] is True
    assert not marker.exists()


@pytest.fixture
def calls(monkeypatch):
    seen = []
    real = gitrun.git

    def counted(where, *args, **kwargs):
        seen.append(args[0])
        return real(where, *args, **kwargs)

    monkeypatch.setattr(gitrun, "git", counted)
    return seen


def test_cache_within_the_fact_time(rt, tmp_path, calls):
    path = repo(tmp_path, "r")
    calls.clear()
    found, errors = facts.gather([view(path)], DIRTY, rt.clock.now())
    assert errors == [] and found["box1/fake-1"]["dirty"] is False
    assert calls == ["rev-parse", "config", "status"]
    (path / "a.txt").write_text("two\n")
    rt.clock.advance(59)
    assert facts.gather([view(path)], DIRTY, rt.clock.now())[0]["box1/fake-1"]["dirty"] is False
    assert len(calls) == 3
    rt.clock.advance(2)
    assert facts.gather([view(path)], DIRTY, rt.clock.now())[0]["box1/fake-1"]["dirty"] is True


def test_no_git_for_what_no_rule_can_match(rt, tmp_path, calls):
    path = repo(tmp_path, "r")
    calls.clear()
    idle = view(path, state="idle")
    found, _ = facts.gather([idle], [], rt.clock.now())
    looked_at = view(path, state="done", seen_at="2025-01-01T00:00:01+00:00")
    facts.gather([looked_at], [], rt.clock.now())
    assert calls == [] and found["box1/fake-1"]["top"] == ""
    # a working agent is asked where it is (conflicts), never for its changes
    facts.gather([view(path)], [], rt.clock.now())
    assert calls == ["rev-parse"]


def test_output_unchanged_counts_from_when_it_was_first_seen(rt):
    watch = rules.compile_rules([{"name": "o", "when": {"output_unchanged": 60}, "flag": "f"}], "t")
    first = view(last_output="thinking", state="idle")
    assert facts.gather([first], watch, rt.clock.now())[0]["box1/fake-1"]["output_unchanged_s"] == 0
    rt.clock.advance(90)
    assert (
        facts.gather([first], watch, rt.clock.now())[0]["box1/fake-1"]["output_unchanged_s"] == 90
    )
    other = view(last_output="done", state="idle")
    assert facts.gather([other], watch, rt.clock.now())[0]["box1/fake-1"]["output_unchanged_s"] == 0


def test_another_machine_answers(rt, monkeypatch):
    asked = []

    def call(host, op, payload, timeout):
        asked.append((host, op, payload))
        said = {"top": "/w/app", "common": "/w/app/.git", "branch": "main", "dirty": True, "x": 1}
        return {"facts": {"fake-1": said}}

    monkeypatch.setattr(facts.node, "call", call)
    found, errors = facts.gather([view("/w/app", host="box2")], DIRTY, rt.clock.now())
    assert errors == [] and found["box2/fake-1"]["dirty"] is True
    assert found["box2/fake-1"]["top"] == "/w/app" and "x" not in found["box2/fake-1"]
    assert asked[0][1] == "triage.facts" and asked[0][2]["dirty"] == ["fake-1"]
    assert asked[0][2]["actor"]["human"] is False


def test_a_machine_without_the_plugin_is_said_and_left_alone(rt, monkeypatch):
    asked = []

    def call(*args, **kwargs):
        asked.append(args)
        raise Refused("unsupported", "no node op")

    monkeypatch.setattr(facts.node, "call", call)
    for _ in range(2):
        found, errors = facts.gather([view("/w", host="box2")], DIRTY, rt.clock.now())
        assert errors == ["box2: triage is not installed there"]
        assert found["box2/fake-1"]["dirty"] is None
    assert len(asked) == 1


def test_a_machine_that_is_down(rt, monkeypatch):
    def call(*args, **kwargs):
        raise Refused("host_down", "no", host="box2", status="timeout")

    monkeypatch.setattr(facts.node, "call", call)
    assert facts.gather([view("/w", host="box2")], DIRTY, rt.clock.now())[1] == [
        "box2: host_down (timeout)"
    ]


def test_the_node_op_takes_only_keys(rt, tmp_path):
    path, other = repo(tmp_path, "r"), repo(tmp_path, "other")
    records.context().store.create(agent("fake-1", cwd=str(path)))
    payload = {"keys": ["fake-1", "fake-9", "../x", 7], "dirty": ["fake-1"], "cwd": str(other)}
    found = facts.node_op(payload)["facts"]
    assert list(found) == ["fake-1"] and found["fake-1"]["top"] == str(path)
    assert facts.node_op({"keys": "fake-1"}) == {"facts": {}}


def test_without_git(rt, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    found, errors = facts.gather([view(tmp_path)], DIRTY, rt.clock.now())
    assert errors == ["git is not installed on box1"]
    assert found["box1/fake-1"]["dirty"] is None
    # nothing was kept: the next program, which finds git, is not told "unknown"
    assert "git" not in rt.store("facts").read()["items"]["box1/fake-1"]


def test_a_machine_without_git_is_said(rt, monkeypatch):
    monkeypatch.setattr(facts.node, "call", lambda *a, **kw: {"facts": {}, "git": False})
    for _ in range(2):
        _, errors = facts.gather([view("/w", host="box2")], DIRTY, rt.clock.now())
        assert errors == ["git is not installed on box2"]
