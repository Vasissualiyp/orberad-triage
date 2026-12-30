import pytest
from agentctl_core.agents import records
from agentctl_core.kernel.errors import Refused

from actl_triage import runtime, worktrees
from conftest import agent, git, repo


@pytest.fixture
def trees(rt, tmp_path):
    """A repository with three linked worktrees: ahead of main, dirty and detached."""
    path = repo(tmp_path, "app")
    ahead, dirty, detached = (tmp_path / f"app-{n}" for n in ("ahead", "dirty", "loose"))
    git(path, "worktree", "add", "-b", "feature", str(ahead))
    git(path, "branch", "--set-upstream-to", "main", "feature")
    (ahead / "b.txt").write_text("b")
    git(ahead, "add", "b.txt")
    git(ahead, "commit", "-m", "second")
    git(path, "worktree", "add", "-b", "fix", str(dirty))
    (dirty / "a.txt").write_text("changed")
    (dirty / "new.txt").write_text("new")
    git(path, "worktree", "add", "--detach", str(detached))
    return path, ahead, dirty, detached


def test_rows_of_the_repository_an_agent_uses(trees):
    _, ahead, dirty, detached = trees
    store = records.context().store
    store.create(agent("fake-1", cwd=str(dirty), name="otter"))
    store.create(agent("fake-2", cwd=str(ahead), state="dead"))
    rows = {r["path"]: r for r in worktrees.local_rows()}
    assert set(rows) == {str(ahead), str(dirty), str(detached)}
    assert (rows[str(ahead)]["ahead"], rows[str(ahead)]["behind"]) == (1, 0)
    assert rows[str(ahead)]["agent"] == ""
    assert rows[str(dirty)] | {"head": "", "host": ""} == {
        "host": "",
        "repo": "app",
        "path": str(dirty),
        "branch": "fix",
        "head": "",
        "ahead": None,
        "behind": None,
        "dirty": 2,
        "locked": False,
        "prunable": False,
        "agent": "otter",
    }
    assert rows[str(detached)]["branch"] == "(detached)"


def test_repositories_from_the_settings_and_none_from_a_payload(trees, tmp_path, own_home):
    path = trees[0]
    runtime.for_tests(tmp_path / "other", {"repos": [str(path)]})
    assert len(worktrees.local_rows()) == 3
    runtime.for_tests(tmp_path / "none")
    assert worktrees.node_op({}) == {"worktrees": []}
    asked = {"repos": [str(path)], "path": str(path), "cwd": str(path)}
    assert worktrees.node_op(asked) == {"worktrees": []}


def test_every_machine(trees, monkeypatch):
    conf = 'n = 0\n[[hosts]]\nname = "box2"\n[[hosts]]\nname = "box3"\n'
    path = records.context().paths.config_file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(conf)
    records.use(None)

    def call(host, op, payload, timeout):
        assert (op, list(payload)) == ("triage.worktrees", ["actor"])
        if host == "box3":
            raise Refused("host_down", "no", host=host, status="timeout")
        row = {"path": "/w/x", "repo": "x", "dirty": True, "ahead": 2, "host": "liar", "z": 1}
        return {"worktrees": [row, "junk"]}

    monkeypatch.setattr(worktrees.node, "call", call)
    found = worktrees.collect(all_hosts=True)
    assert found["errors"] == [{"host": "box3", "error": "host_down (timeout)"}]
    (row,) = found["worktrees"]
    assert (row["host"], row["dirty"], row["ahead"]) == ("box2", None, 2)
    assert "z" not in row
