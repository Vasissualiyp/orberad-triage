"""No test, and no process it starts, may reach the real home of whoever runs it."""

import json
import os
import pwd
import subprocess
import sys
from pathlib import Path

import conftest

REAL_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()


def outside_real_home(env: dict) -> None:
    for name in conftest.HOME_VARIABLES:
        value = env.get(name)
        assert value, f"{name} is not set"
        found = Path(value).resolve()
        assert found != REAL_HOME and REAL_HOME not in found.parents, f"{name} = {value}"
        assert str(REAL_HOME) not in value, f"{name} = {value}"


def test_no_variable_points_into_the_real_home():
    outside_real_home(dict(os.environ))
    outside_real_home(conftest.AT_IMPORT)


def test_a_child_process_gets_the_same_environment():
    code = "import json, os; print(json.dumps(dict(os.environ)))"
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60
    )
    child = json.loads(done.stdout)
    outside_real_home(child)
    assert all(child[name] == os.environ[name] for name in conftest.HOME_VARIABLES)


def test_the_plugin_never_looks_up_the_account_home():
    src = Path(__file__).resolve().parent.parent / "src"
    for path in src.rglob("*.py"):
        text = path.read_text()
        assert "expanduser" not in text and "Path.home" not in text, path.name
