"""The only place that runs git.

Never a program that the repository's own configuration names (fsmonitor, hooks, content filters,
the remote of a partial clone), never the index lock an agent may need, never a prompt, a time
limit that holds even when a grandchild keeps the pipe, and bounded output.
"""

from __future__ import annotations

import atexit
import contextlib
import os
import selectors
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Mapping
from pathlib import Path

from orberad_triage import runtime, settings

OUTPUT_MAX = 2 * 1024 * 1024
_OPTIONS = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null")
_ENV = {
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_TERMINAL_PROMPT": "0",
    # an object that a partial clone lacks is not fetched; the second line is for older gits
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_ALLOW_PROTOCOL": "none",
    "LC_ALL": "C",
}
_PERSONS = ("system", "global", "command")  # the scopes that are not the repository's
_running: set[subprocess.Popen] = set()
_lock = threading.Lock()


def available() -> bool:
    return shutil.which("git") is not None


def git(
    where: str | Path,
    *args: str,
    timeout: float | None = None,
    git_dir: bool = False,
    config: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """(exit code, stdout) on exit 0, (exit code, stderr) otherwise; (-1, "") when git cannot
    run, takes too long or says too much. `config` wins over every configuration file."""
    if timeout is None:
        timeout = (
            runtime.setting("git_timeout_s")
            if runtime.bound()
            else settings.DEFAULTS["git_timeout_s"]
        )
    argv = ["git", *_OPTIONS, "--git-dir" if git_dir else "-C", str(where), *args]
    # No GIT_* of the caller: they name configuration, directories, programs and trace files.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | _ENV
    if config:
        env["GIT_CONFIG_COUNT"] = str(len(config))
        for number, (name, value) in enumerate(config.items()):
            env |= {f"GIT_CONFIG_KEY_{number}": name, f"GIT_CONFIG_VALUE_{number}": value}
    try:
        process = subprocess.Popen(  # noqa: S603 - "git", never a shell
            argv,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            process_group=0,
        )
    except (OSError, ValueError):
        return -1, ""
    with _lock:
        _running.add(process)
    try:
        found = _collect(process, time.monotonic() + timeout)
    finally:
        _end(process)
    if found is None:
        return -1, ""
    code = process.returncode
    return code, found[0 if code == 0 else 1].decode("utf-8", errors="replace")


def status(where: str | Path, *args: str) -> tuple[int, str]:
    """`git status --porcelain`, with the content filters of the repository's own configuration
    switched off: status would run them on files that look changed. Those of the person's own
    configuration still run. Submodules are not entered: git would run a second status there
    without our options."""
    asked = ("config", "-z", "--show-scope", "--name-only", "--get-regexp", r"^filter\.")
    code, out = git(where, *asked)
    if code not in (0, 1):  # 1: there are none
        return -1, ""
    off: dict[str, str] = {}
    words = out.split("\0") if code == 0 else []
    for scope, key in zip(words[::2], words[1::2], strict=False):
        if scope not in _PERSONS:
            name = key.rpartition(".")[0]
            off |= {f"{name}.clean": "", f"{name}.process": "", f"{name}.required": "false"}
    return git(where, "status", "--porcelain", "--ignore-submodules=dirty", *args, config=off)


def _collect(process: subprocess.Popen, deadline: float) -> tuple[bytes, bytes] | None:
    """What it printed, or None when the time or the size limit was passed."""
    parts: tuple[bytearray, bytearray] = (bytearray(), bytearray())
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ, parts[0])
        selector.register(process.stderr, selectors.EVENT_READ, parts[1])
        while selector.get_map():
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            for key, _events in selector.select(left):
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                key.data.extend(chunk)
                if len(key.data) > OUTPUT_MAX:
                    return None
    return (bytes(parts[0]), bytes(parts[1])) if _exited(process, deadline) else None


def _exited(process: subprocess.Popen, deadline: float) -> bool:
    """Wait for its end but leave it unreaped, so that its number is still its own in `_end`."""
    if not hasattr(os, "waitid"):  # macOS before Python 3.13: `_end` then finds it reaped
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(max(0.0, deadline - time.monotonic()))
        return process.returncode is not None
    pause = 0.0005
    while True:
        try:
            if os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                return True
        except ChildProcessError:  # somebody else reaped it
            process.wait()
            return True
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(pause, left))
        pause = min(pause * 2, 0.05)


def _kill(process: subprocess.Popen) -> None:
    """End its whole group, so that what git started goes too. Never after it was reaped: the
    number may belong to somebody else by then."""
    with _lock:
        _running.discard(process)
        if process.returncode is None:
            with contextlib.suppress(OSError):
                os.killpg(process.pid, signal.SIGKILL)


def _end(process: subprocess.Popen) -> None:
    """Leave no child behind."""
    _kill(process)
    process.wait()
    for pipe in (process.stdout, process.stderr):
        if pipe:
            pipe.close()


@atexit.register
def _end_all() -> None:
    """The program ends while a worker's git still runs."""
    with _lock:
        left = list(_running)
    for process in left:
        _kill(process)
