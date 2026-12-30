import ast
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from orberad_triage import gitrun

SRC = Path(__file__).resolve().parent.parent / "src" / "orberad_triage"


def test_argv_and_environment(monkeypatch, tmp_path):
    seen = {}
    real = subprocess.Popen

    def spy(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        return real(argv, **kwargs)

    monkeypatch.setenv("GIT_DIR", str(tmp_path))
    monkeypatch.setattr(subprocess, "Popen", spy)
    gitrun.git(tmp_path, "status")
    options = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]
    assert seen["argv"] == ["git", *options, "-C", str(tmp_path), "status"]
    assert seen["env"]["GIT_OPTIONAL_LOCKS"] == "0"
    assert "GIT_DIR" not in seen["env"]
    assert seen["stdin"] == subprocess.DEVNULL
    gitrun.git(tmp_path, "status", git_dir=True)
    assert seen["argv"][5] == "--git-dir"


def fake_git(tmp_path, monkeypatch, body: str) -> None:
    program = tmp_path / "bin" / "git"
    program.parent.mkdir()
    program.write_text(f"#!/bin/sh\n{body}\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")


def test_a_hanging_git_is_ended_with_what_it_started(monkeypatch, tmp_path):
    # the grandchild keeps the pipe open after the shell is gone
    fake_git(tmp_path, monkeypatch, "sleep 60 &\nsleep 60")
    started = time.monotonic()
    assert gitrun.git(tmp_path, "status", timeout=0.5) == (-1, "")
    assert time.monotonic() - started < 30


def gone(pid: int) -> bool:
    """Ended: no such process, or one that only waits to be reaped by whoever adopted it."""
    try:
        with open(f"/proc/{pid}/stat") as handle:
            return handle.read().rpartition(")")[2].split()[0] in "ZX"
    except (FileNotFoundError, ProcessLookupError):
        return True


def soon(check) -> bool:
    end = time.monotonic() + 30
    while not check() and time.monotonic() < end:
        time.sleep(0.05)
    return check()


def test_what_a_finished_git_left_running_is_ended(monkeypatch, tmp_path):
    note = tmp_path / "pid"
    fake_git(tmp_path, monkeypatch, f"sleep 60 >/dev/null 2>&1 &\necho $! >{note}\necho done")
    assert gitrun.git(tmp_path, "status", timeout=30) == (0, "done\n")
    assert soon(lambda: gone(int(note.read_text())))


def test_only_a_process_that_is_not_reaped_is_signalled(monkeypatch, tmp_path):
    """After that its number may belong to somebody else."""
    signalled = []

    def spy(group, number):
        with open(f"/proc/{group}/stat") as handle:  # still ours: running, or ended and unreaped
            signalled.append(handle.read().split()[0])

    monkeypatch.setattr(os, "killpg", spy)
    fake_git(tmp_path, monkeypatch, "exit 0")
    assert gitrun.git(tmp_path, "status", timeout=30) == (0, "")
    assert len(signalled) == 1
    ended = subprocess.Popen(["true"])
    ended.wait()
    gitrun._kill(ended)
    assert len(signalled) == 1


def test_a_git_that_runs_when_the_program_ends_is_ended_too(monkeypatch, tmp_path):
    note = tmp_path / "pid"
    fake_git(tmp_path, monkeypatch, f"echo $$ >{note}.part\nmv {note}.part {note}\nexec sleep 60")
    code = (
        "import sys, threading, time, pathlib; sys.path.insert(0, sys.argv[1])\n"
        "from orberad_triage import gitrun\n"
        "work = lambda: gitrun.git('/', 'status', timeout=50)\n"
        "threading.Thread(target=work, daemon=True).start()\n"
        "while not pathlib.Path(sys.argv[2]).exists(): time.sleep(0.02)\n"
    )
    subprocess.run([sys.executable, "-P", "-c", code, str(SRC.parent), str(note)], check=True)
    pid = int(note.read_text())
    try:
        assert soon(lambda: gone(pid))
    finally:
        if not gone(pid):
            os.kill(pid, signal.SIGKILL)


def test_too_much_output_is_no_answer(monkeypatch, tmp_path):
    fake_git(tmp_path, monkeypatch, "exec yes")
    assert gitrun.git(tmp_path, "status", timeout=30) == (-1, "")


def test_failure_answers_stderr(monkeypatch, tmp_path):
    fake_git(tmp_path, monkeypatch, "echo out; echo why >&2; exit 3")
    assert gitrun.git(tmp_path, "status") == (3, "why\n")


def test_nothing_else_runs_git():
    found = []
    for path in SRC.rglob("*.py"):
        if path.name == "gitrun.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.List) and node.elts:
                first = node.elts[0]
                if isinstance(first, ast.Constant) and first.value == "git":
                    found.append(f"{path.name}:{node.lineno}")
    assert found == []
