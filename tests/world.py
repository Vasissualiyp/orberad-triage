"""Running `orberad` with the plugin, as a person would, in the temporary home of the test."""

import json
import os
import subprocess
import sys
from pathlib import Path

from orberad.kernel.paths import Paths
from orberad.testing import plugins

TREE = Path(__file__).resolve().parent.parent


def home(settings: str = "") -> Paths:
    """The test's ORBERAD_HOME with the plugin in `[plugins] paths` and these config lines."""
    plugins.home_with(TREE, Path(os.environ["ORBERAD_HOME"]))
    paths = Paths.from_env()
    if settings:
        (paths.config_d / "20-triage.toml").write_text(settings, encoding="utf-8")
    return paths


def orberad(*args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-P", "-m", "orberad", *args],
        env={**os.environ, "ORBERAD_HOST_NAME": "box1"},
        input=stdin,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )


def answer(*args: str) -> dict:
    done = orberad(*args, "--json")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)
