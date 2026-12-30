import unicodedata

from agentctl_core.model.ids import sid

from actl_triage import render, rules
from conftest import agent

NOW = 1_735_700_400.0  # 2025-01-01T03:00:00Z
HOSTILE = "x\x1b]0;t\x07\r\u202e\x9b"
ONE, TWO = sid("box1", "fake-1"), sid("box1", "fake-2")


def plain(text: str) -> str:
    assert not [c for c in text if unicodedata.category(c) == "Cc" and c != "\n"], repr(text)
    assert "\u202e" not in text
    return text


def test_flags():
    flag = {"rule": "idle-dirty", "text": "idle with changes", "notify": True, "escalate": False}
    records = {
        "box1/fake-1": agent("fake-1", name="otter", project="app", state="done",
                             state_since="2025-01-01T02:18:00+00:00"),
        "box1/fake-2": agent("fake-2", project=HOSTILE),
    }  # fmt: skip
    data = {
        "flags": {"box1/fake-1": [flag], "box1/fake-2": [{**flag, "escalate": True}]},
        "errors": [HOSTILE],
    }
    first, second, warning = plain(render.flags_text(data, records, NOW)).split("\n")
    assert first == f"{ONE} otter  box1 app  done 42m     ⚑ idle-dirty: idle with changes (notify)"
    assert second.startswith(f"{TWO} -      box1 x")
    assert second.endswith("(notify) (escalate)")
    assert warning == "⚠ x"
    assert render.flags_text({"flags": {}, "errors": []}, {}, NOW) == "No flags."
    removed = plain(render.flags_text({**data, "errors": []}, {}, NOW)).split("\n")[0]
    assert removed.split()[:5] == [ONE, "-", "box1", "-", "⚑"]


def test_rules(monkeypatch):
    monkeypatch.setenv("HOME", "/tmp/h")
    found = rules.compile_rules(
        [
            {"name": "idle-dirty", "flag": "idle", "when": {"state": ["done", "idle"],
             "for": "30m", "git_dirty": True}},
            {"name": "limit-reset", "flag": "again?", "notify": True,
             "when": {"state": "limited", "reset_passed": True}},
        ],
        "/tmp/h/triage.toml",
    )  # fmt: skip
    data = {"file": "/tmp/h/triage.toml", "rules": found, "errors": []}
    one, two, source = plain(render.rules_text(data)).split("\n")
    assert one == 'idle-dirty     state=done,idle for=30m git_dirty=true          flag "idle"'
    assert (
        two
        == 'limit-reset    state=limited reset_passed=true                 flag "again?"  notify'
    )
    assert source == "from ~/triage.toml (2 rules)"
    assert "--example" in render.rules_text({**data, "rules": []})


def test_conflicts(monkeypatch):
    monkeypatch.setenv("HOME", "/tmp/h")
    agents = [
        {"sid": "aaaaaa", "name": "otter", "state": "working", "cwd": "/tmp/h/src/app"},
        {"sid": "bbbbbb", "name": "", "state": "done", "cwd": "/tmp/h/wt" + HOSTILE},
    ]
    checkout = {"kind": "checkout", "host": "box1", "top": "/tmp/h/src/app", "agents": agents}
    branch = {
        "kind": "branch",
        "host": "box1",
        "repo": "app",
        "branch": HOSTILE,
        "agents": agents,
        "checkouts": 2,
    }
    text = plain(render.conflicts_text({"conflicts": [checkout, branch], "errors": []}))
    lines = text.split("\n")
    assert lines[0] == "⚔ box1 ~/src/app  one checkout, 2 agents"
    assert lines[1] == "    aaaaaa otter  working"
    assert lines[3] == "⚔ box1 app  branch x in 2 checkouts"
    assert lines[4] == "    aaaaaa otter  working  ~/src/app"
    assert render.conflicts_text({"conflicts": [], "errors": []}) == "No conflicts."


def test_worktrees(monkeypatch):
    monkeypatch.setenv("HOME", "/tmp/h")
    row = {"host": "box1", "repo": "app", "path": "/tmp/h/app-wt", "branch": HOSTILE, "ahead": 2,
           "behind": 0, "dirty": None, "agent": ""}  # fmt: skip
    data = {"worktrees": [row], "errors": [{"host": "box2", "error": "down"}]}
    head, line, warning = plain(render.worktrees_text(data)).split("\n")
    assert head.split() == [
        "HOST",
        "REPO",
        "WORKTREE",
        "BRANCH",
        "AHEAD",
        "BEHIND",
        "DIRTY",
        "AGENT",
    ]
    assert line.split() == ["box1", "app", "~/app-wt", "x", "2", "0", "-", "-"]
    assert warning == "⚠ box2: down"
    assert render.worktrees_text({"worktrees": [], "errors": []}) == "No worktrees."


def test_status():
    row = {"sid": "aaaaaa", "name": "otter", "word": "needs_permission", "for_s": 720,
           "conflicts": ["bbbbbb"], "flags": [], "last_output": "Allow it?" + HOSTILE}  # fmt: skip
    done = {**row, "name": "", "word": "done", "conflicts": [], "flags": [{"text": HOSTILE}],
            "last_output": ""}  # fmt: skip
    group = {"name": "app" + HOSTILE, "hosts": ["box1"], "flags": ["needs you", "flagged"],
             "agents": [row, done], "extra": ["jobs: 2 running"]}  # fmt: skip
    down = {"host": "box3", "status": "timeout", "error": "e", "age_s": 300}
    data = {"projects": [group], "lines": [], "unmatched": ["zzz"], "limits": ["T: 5h 1%"],
            "hosts_down": [down]}  # fmt: skip
    assert plain(render.status_text(data)).split("\n") == [
        "appx · box1  [needs you, flagged]",
        "  ! aaaaaa otter needs permission 12m  ⚔ bbbbbb",
        '     "Allow it?x"',
        "  ✓ aaaaaa done 12m  ⚑ x",
        "  jobs: 2 running",
        "zzz: no match",
        "⚠ offline: box3 (timeout, last seen 5m ago)",
        "T: 5h 1%",
    ]
    empty = {"projects": [], "lines": [], "unmatched": [], "limits": [], "hosts_down": []}
    assert render.status_text(empty) == "No agents."


def test_digest():
    row = {"project": "app", "sid": "aaaaaa", "host": "box1", "branch": "feature-x",
           "kind": "claude", "model": "sonnet" + HOSTILE, "state": "needs_permission",
           "word": "needs permission", "state_for_s": 720, "asked": "add tests",
           "summary": "", "attention": "Allow it?", "last_output": "Allow it?"}  # fmt: skip
    quiet = {**row, "branch": "main", "model": "", "state": "done", "word": "done",
             "attention": "", "last_output": "All green."}  # fmt: skip
    data = {"rows": [row, quiet], "hosts_down": [],
            "counts": {"need_you": 1, "working": 0, "background": 0}}  # fmt: skip
    assert plain(render.digest_text(data, "12h")).split("\n") == [
        "2 agents active in the last 12h: 1 need you, 0 working, 0 waiting on background work",
        "app:",
        "  ! aaaaaa box1@feature-x claude sonnetx needs permission for 12m",
        "      asked: add tests",
        "  ✓ aaaaaa box1 claude done for 12m",
        "      asked: add tests",
        "      last_output: All green.",
    ]
