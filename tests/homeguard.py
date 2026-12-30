"""No test, and no process a test starts, may reach the home of the person who runs the tests.

Imported by conftest before anything of the plugin. The homes in the environment become an empty
temporary one at once, for what runs outside a single test too. From then on Python itself asks us
before it starts a process, whichever way (subprocess, asyncio, os.system, os.posix_spawn, os.exec
after a fork): one that has no HOME (a program then asks the account's own), or has a home outside
the temporary directory, is refused.

Not seen: what a started program gives to its own children, and a home that a script removes or
composes itself."""

from __future__ import annotations

import os
import re
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

TEMP = Path(tempfile.gettempdir()).resolve()
XDG = ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")
TOOLS = ("CLAUDE_CONFIG_DIR", "CODEX_HOME")
HOMES = ("HOME", "ORBERAD_HOME", *XDG, *TOOLS)
# NAME=/path in an argument: `env HOME=/x`, `tmux -e HOME=/x`, `sh -c "HOME=/x program"`
GIVEN = re.compile(rf"""(?:^|[\s;&|('"])({"|".join(HOMES)})=['"]?(/[^\s'";&|)]*)""")
# audit event -> where its command and its environment are among its arguments
STARTS = {
    "subprocess.Popen": (1, 3),
    "os.posix_spawn": (1, 2),
    "os.exec": (1, 2),
    "os.system": (0, None),
}


class RealHome(BaseException):
    """Not an Exception: code under test that catches everything must not hide it."""


def is_temporary(path: str | Path) -> bool:
    found = Path(path).resolve()
    return found != TEMP and found.is_relative_to(TEMP)


def check_env(env: Mapping | None) -> None:
    """Raise RealHome unless a process with this environment has only temporary homes."""
    env = {os.fsdecode(k): os.fsdecode(v) for k, v in (os.environ if env is None else env).items()}
    if not env.get("HOME"):
        raise RealHome("a test starts a process without HOME: it would use the account's own home")
    for name in HOMES:
        if env.get(name) and not is_temporary(env[name]):
            raise RealHome(f"a test starts a process with {name}={env[name]}, not a temporary one")


def check_command(command: object) -> None:
    """Raise RealHome when an argument sets a home that is not temporary."""
    words = command if isinstance(command, (list, tuple)) else [command]
    for word in words:
        for name, path in GIVEN.findall(os.fsdecode(word)):
            if not is_temporary(path):
                raise RealHome(f"a test starts a command that sets {name}={path}")


def _leave_home() -> tempfile.TemporaryDirectory:
    kept = tempfile.TemporaryDirectory(prefix="orberad-test-home-", ignore_cleanup_errors=True)
    home = Path(kept.name)
    os.environ.update({"HOME": str(home), "ORBERAD_HOME": str(home / "orberad")})
    os.environ.update({name: str(home / name.lower()) for name in XDG})
    for name in TOOLS:
        os.environ.pop(name, None)
    return kept


def _asked(event: str, args: tuple) -> None:
    if event in STARTS:
        command, env = STARTS[event]
        check_env(None if env is None else args[env])
        check_command(args[command])


_kept = _leave_home()  # removed when the run ends
sys.addaudithook(_asked)
