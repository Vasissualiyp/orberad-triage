"""Every test, and this process from the moment it starts, lives in a temporary home.

`homeguard` comes first: it leaves the real home at import and refuses every child process that
has no temporary one.
"""

import os
from pathlib import Path

import homeguard

TOOL_HOMES = {"CLAUDE_CONFIG_DIR": "claude", "CODEX_HOME": "codex"}
_HOME = Path(os.environ["HOME"])  # homeguard's
os.environ.update({name: str(_HOME / part) for name, part in TOOL_HOMES.items()})
HOME_VARIABLES = ("HOME", "ACTL_HOME", *homeguard.XDG, *TOOL_HOMES)
AT_IMPORT = {name: os.environ[name] for name in HOME_VARIABLES}

import subprocess  # noqa: E402

import pytest  # noqa: E402
from agentctl_core.agents import records  # noqa: E402
from agentctl_core.model.ids import own_host  # noqa: E402
from agentctl_core.model.types import Agent  # noqa: E402

from actl_triage import runtime  # noqa: E402

pytest_plugins = ["agentctl_core.testing.isolation"]


@pytest.fixture(autouse=True)
def own_home(isolated, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Core's isolation gives HOME, ACTL_HOME and the XDG roots; the tools' homes beside them."""
    for name, part in TOOL_HOMES.items():
        monkeypatch.setenv(name, str(tmp_path / "env" / part))
    return {name: os.environ[name] for name in HOME_VARIABLES}


@pytest.fixture
def rt(own_home):
    records.use(None)
    yield runtime.for_tests(Path(own_home["ACTL_HOME"]))
    records.use(None)


def git(where: Path, *args: str) -> str:
    who = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    done = subprocess.run(
        ["git", *who, "-C", str(where), *args],
        env=dict(os.environ),
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def repo(tmp_path: Path, name: str) -> Path:
    """A repository on main with one commit of the file `a.txt`."""
    path = tmp_path / name
    path.mkdir()
    git(path, "init", "-b", "main")
    (path / "a.txt").write_text("one\n")
    git(path, "add", "a.txt")
    git(path, "commit", "-m", "first")
    return path


def agent(key: str, **fields) -> Agent:
    fields.setdefault("host", own_host())
    fields.setdefault("state", "working")
    fields.setdefault("state_since", "2025-01-01T00:00:00+00:00")
    return Agent(key=key, kind="fake", **fields)
