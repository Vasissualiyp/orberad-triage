"""The guard that keeps the tests out of the real home. What is started here does nothing, in case
the guard ever lets it through."""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path

import pytest

import homeguard
from homeguard import RealHome

OUTSIDE = "/srv/kite"
PATH = os.environ.get("PATH", "")


def by_subprocess(env: dict) -> int:
    return subprocess.run(["true"], env=env, check=False).returncode


def by_position(env: dict) -> int:
    with subprocess.Popen(["true"], -1, None, None, None, None, None, True, False, None, env) as p:
        return p.wait()


def by_shell(env: dict) -> int:
    return subprocess.run("true", shell=True, env=env, check=False).returncode


def by_spawn(env: dict) -> int:
    pid = os.posix_spawn("/bin/sh", ["sh", "-c", "true"], env)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def by_asyncio(env: dict) -> int:
    async def start() -> int:
        return await (await asyncio.create_subprocess_exec("true", env=env)).wait()

    return asyncio.run(start())


WAYS = [by_subprocess, by_position, by_shell, by_spawn, by_asyncio]


@pytest.mark.parametrize("start", WAYS)
def test_a_process_needs_a_temporary_home(start, tmp_path):
    good = {"PATH": PATH, "HOME": str(tmp_path)}
    assert start(good) == 0
    assert start({**good, "CLAUDE_CONFIG_DIR": str(tmp_path / "c")}) == 0
    for bad in (
        {"PATH": PATH},
        {**good, "HOME": ""},
        {**good, "HOME": OUTSIDE},
        {**good, "HOME": str(homeguard.TEMP)},
        {**good, "HOME": f"{tmp_path}/../../../../../../srv"},
        *({**good, name: OUTSIDE} for name in homeguard.HOMES),
    ):
        with pytest.raises(RealHome):
            start(bad)


def test_the_environment_of_the_tests_counts_too(monkeypatch):
    assert os.system("true") == 0
    assert subprocess.run(["true"], check=False).returncode == 0
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", OUTSIDE)
    with pytest.raises(RealHome):
        os.system("true")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    monkeypatch.delenv("HOME")
    with pytest.raises(RealHome):
        os.system("true")
    with pytest.raises(RealHome):
        subprocess.run(["true"], check=False)


def test_a_program_after_a_fork(tmp_path):
    """The child is refused in the child: it ends with 127 and runs nothing."""
    good = {"PATH": PATH, "HOME": str(tmp_path)}
    assert os.spawnvpe(os.P_WAIT, "true", ["true"], good) == 0
    assert os.spawnvpe(os.P_WAIT, "true", ["true"], {"PATH": PATH}) == 127


@pytest.mark.parametrize(
    "command",
    [
        ["true", f"HOME={OUTSIDE}"],
        ["true", "-e", f"CODEX_HOME={OUTSIDE}"],
        ["sh", "-c", f"true; ORBERAD_HOME='{OUTSIDE}' true"],
    ],
)
def test_a_home_among_the_arguments(command, tmp_path):
    with pytest.raises(RealHome):
        subprocess.run(command, check=False)
    fine = [word.replace(OUTSIDE, str(tmp_path)) for word in command]
    assert subprocess.run(fine, check=False).returncode == 0


def test_the_homes_of_this_process_are_temporary():
    assert homeguard.is_temporary(Path.home())
    assert not homeguard.is_temporary(OUTSIDE)
    assert not issubclass(RealHome, Exception)  # `except Exception` does not hide it
