"""A real `actl web serve`, a real tmux and core's stand-in agents; a second machine through the
stand-in ssh. Nothing is contacted."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from agentctl_core import agents
from agentctl_core.agents import records
from agentctl_core.kernel.journal import Journal
from agentctl_core.model.types import Actor, StartSpec
from agentctl_core.testing import plugins, twohosts, web

from conftest import repo
from world import TREE, home

SETTINGS = "[plugins.triage]\npass_s = 5\nfact_ttl_s = 5\n"
RULE = (
    "[[rule]]\nname = 'dirty'\nwhen = {{ state = ['working', 'done', 'idle'], git_dirty = true }}\n"
    "flag = '{}'\nescalate = true\n"
)


def until(check, timeout: float = 60.0):
    end = time.monotonic() + timeout
    while True:
        found = check()
        if found:
            return found
        assert time.monotonic() < end, "it did not happen"
        time.sleep(0.25)


def journal(paths, name: str) -> list:
    log = Journal(paths.journal_dir)
    return [e for day in log.days() for _, e in log.read(day) if e.name == name]


@pytest.fixture
def paths(own_home, real_tmux_bin):
    records.use(None)
    yield home(SETTINGS)
    records.context().tmux().kill_server()
    records.use(None)


def start(cwd: Path) -> str:
    spec = StartSpec(kind="fake", cwd=str(cwd), actor=Actor("cli", human=True), prompt="hello")
    rec = agents.start(spec)
    until(lambda: records.context().store.get(rec.key).state == "done")
    return f"{rec.host}/{rec.key}"


def cards(session) -> dict:
    found = session.get("/api/fleet").json()["cards"]
    return {c["ref"]: (c.get("x") or {}).get("triage") for c in found}


def revisions() -> list:
    return sorted((r.key, r.rev) for r in records.context().store.all())


def test_badges_notes_and_an_edited_rules_file(paths, tmp_path):
    tree = repo(tmp_path, "demo-project")
    refs = [start(tree), start(tree)]
    rules = paths.config_dir / "triage.toml"
    with web.ServerProcess() as server:
        session = web.pair(server.url, server.pair_link)
        port = server.port

        def clashing():
            found = cards(session)
            return all((found.get(r) or {}).get("conflicts") for r in refs) and found

        shown = until(clashing)
        assert [shown[r]["flags"] for r in refs] == [[], []]
        before = revisions()
        rules.write_text(RULE.format("uncommitted work"))
        (tree / "a.txt").write_text("changed\n")

        def flagged(text):
            found = cards(session)
            wanted = [{"text": text}]
            return all((found.get(r) or {}).get("flags") == wanted for r in refs) and found

        shown = until(lambda: flagged("uncommitted work"))
        assert str(tmp_path) not in json.dumps([shown[r] for r in refs])
        assert revisions() == before, "the badges came without a change of a record"
        until(lambda: len(journal(paths, "notify.request")) >= 2)
        rules.write_text(RULE.format("still uncommitted"))
        until(lambda: flagged("still uncommitted"))
        assert "Traceback" not in server.stderr, server.stderr
    with web.ServerProcess(port=port) as server:  # the same address: still paired
        until(lambda: flagged("still uncommitted"))
        time.sleep(11)  # two more passes
        assert "Traceback" not in server.stderr, server.stderr
    sent = journal(paths, "notify.request")
    assert sorted(e.data["ref"] for e in sent) == sorted(refs)
    assert all("needs you: uncommitted work" in e.data["title"] for e in sent)


def test_the_web_cannot_name_files(paths):
    with web.ServerProcess() as server:
        session = web.pair(server.url, server.pair_link)
        for name, value in (("rules_file", "/tmp/x"), ("repos", ["/tmp"]), ("rule", [{}])):
            found = session.post("/api/settings", {"owner": "triage", "values": {name: value}})
            assert found.status == 400, found.body
            assert b"can only be changed in the config file" in found.body
        found = session.post("/api/settings", {"owner": "triage", "values": {"fact_ttl_s": 30}})
        assert found.status == 200, found.body


def test_another_machine_with_and_without_the_plugin(own_home, real_tmux_bin, tmp_path):
    two = twohosts.make(tmp_path / "two")
    try:
        settings = "[plugins.triage]\npass_s = 0\nfact_ttl_s = 5\n"
        box1, box2 = (two.homes[n] / "actl" for n in ("box1", "box2"))
        plugins.home_with(TREE, box1)
        (box1 / "config" / "config.d" / "20-triage.toml").write_text(settings)
        (box1 / "config" / "triage.toml").write_text(RULE.format("uncommitted work"))
        tree = repo(two.homes["box2"], "demo-project")
        started = [
            two.json("new", "-k", "fake", "-C", str(tree), "hi", on="box2") for _ in range(2)
        ]
        assert started
        (tree / "a.txt").write_text("changed\n")

        def said():
            found = two.json("triage", "conflicts")
            return found["errors"] == ["box2: triage is not installed there"] and found

        assert until(said)["conflicts"] == []
        plugins.home_with(TREE, box2)

        def clash():
            return two.json("triage", "conflicts")["conflicts"]

        (found,) = until(clash)
        assert (found["host"], found["kind"], found["top"]) == ("box2", "checkout", str(tree))
        assert len(found["refs"]) == 2
        flags = two.json("triage", "flags")
        assert sorted(flags["flags"]) == found["refs"] and flags["errors"] == []
        text = two.actl("triage", "status").stdout
        assert "demo-project · box2  [conflict, flagged]" in text, text
        assert two.json("triage", "worktrees", "--all") == {"worktrees": [], "errors": []}
    finally:
        two.stop()
