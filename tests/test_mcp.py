import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from orberad.kernel.errors import Refused

from conftest import agent
from orberad_triage import engine, mcp

SRC = Path(__file__).resolve().parent.parent / "src"
CALLER = SimpleNamespace(ref=None, record=None, actor=None)


@pytest.fixture
def made(rt, monkeypatch):
    monkeypatch.setattr(engine.fleet, "records", lambda **kw: [agent("fake-1", project="p")])
    monkeypatch.setattr(engine.fleet, "snapshot", lambda: SimpleNamespace(hosts=()))


def test_tools_are_named_read_only_and_described():
    found = mcp.tools()
    assert [t.name for t in found] == [
        f"triage_{n}" for n in ("flags", "conflicts", "worktrees", "status", "digest")
    ]
    assert all(t.schema["type"] == "object" and t.rails == "read" for t in found)
    assert all(t.description.endswith(".") for t in found)


@pytest.mark.parametrize("tool", mcp.tools(), ids=lambda t: t.name)
def test_every_answer_is_marked_as_data(made, tool):
    assert tool.handler({}, CALLER)["note"] == mcp.DATA_NOTE


def test_a_bad_window_is_refused(made):
    (digest,) = [t for t in mcp.tools() if t.name == "triage_digest"]
    with pytest.raises(Refused, match="90m, 12h or 3d"):
        digest.handler({"since": "soon"}, CALLER)


def test_importing_the_tools_loads_no_surface():
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import orberad_triage.mcp, "
        "orberad_triage.reports, "
        "orberad_triage.status, orberad_triage.digest, orberad_triage.worktrees; "
        "print([m for m in sys.modules if m.startswith(tuple('orberad.' + p for p in "
        "('web', 'cli', 'auth', 'tui'))) or m in ('orberad_triage.cli', 'orberad_triage.render')])"
    )
    done = subprocess.run(
        [sys.executable, "-P", "-c", code, str(SRC)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    assert done.stdout.strip() == "[]"
