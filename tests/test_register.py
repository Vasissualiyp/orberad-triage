import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from orberad.kernel.config import View

import orberad_triage
from orberad_triage import engine, node, runtime, settings

SRC = Path(__file__).resolve().parent.parent / "src"


class Recorder:
    def __init__(self, settings) -> None:
        self.defined, self.items, self.provided, self.ready = [], [], {}, []
        self.settings = View(settings)
        self.paths = self.clock = self.log = self.store = self.journal = None
        self.points = SimpleNamespace(
            define=lambda name, kind, **kw: self.defined.append(name),
            contribute=lambda name, item: self.items.append((name, item)),
        )
        self.services = SimpleNamespace(
            provide=lambda name, obj, version: self.provided.update({name: version})
        )
        self.on_ready = self.ready.append

    def names(self, point, attribute):
        return [getattr(item, attribute) for name, item in self.items if name == point]


SHARED = {
    "core.node_ops": ("op", ["triage.facts", "triage.worktrees"]),
    "core.mcp_tools": (
        "name",
        [f"triage_{n}" for n in ("flags", "conflicts", "worktrees", "status", "digest")],
    ),
}


@pytest.fixture(autouse=True)
def _unbound():
    yield
    runtime._current.clear()


def check_shared(api):
    for point, (attribute, expected) in SHARED.items():
        assert api.names(point, attribute) == expected
    assert api.provided == {"triage.flags": "1.0"}
    assert api.defined == ["triage.sections"]
    assert api.ready == [runtime.attach]


def test_everything_is_contributed():
    api = Recorder({})
    orberad_triage.contributor.register(api)
    check_shared(api)
    assert api.names("core.cli", "name") == ["triage"]
    assert api.names("core.workers", "every") == [15.0]
    assert api.names("core.card_fields", "refresh") == ["triage.cards"]
    assert api.names("core.notify_kinds", "id") == [engine.NOTE_KIND] == ["triage.flag"]
    assert api.names("core.settings", "owner") == ["triage"]
    assert api.names("core.assets", "entries") == [("badges.js",)]


def test_each_setting_is_of_a_known_class():
    properties = settings.SCHEMA["properties"]
    assert set(properties) == set(settings.DEFAULTS)
    file_only = {name for name, rule in properties.items() if rule.get("x-file-only")}
    assert file_only == {"rules_file", "rule", "repos"}
    # core reads saved settings when a process starts
    assert all(rule.get("x-restart") for n, rule in properties.items() if n not in file_only)


def test_no_worker_without_a_period():
    api = Recorder({"pass_s": 0})
    orberad_triage.contributor.register(api)
    assert api.names("core.workers", "id") == []


def test_the_node_entry_has_tools_and_node_ops_only():
    api = Recorder({})
    node.contributor.register(api)
    check_shared(api)
    assert {name for name, _ in api.items} == set(SHARED)


@pytest.mark.parametrize(
    "modules",
    [
        "orberad_triage",
        "orberad_triage.node, orberad_triage.facts, orberad_triage.worktrees, orberad_triage.mcp",
    ],
)
def test_imports_stay_light(modules):
    code = (
        f"import sys; sys.path.insert(0, sys.argv[1]); import {modules}; "
        "parts = tuple('orberad.' + p for p in ('web', 'cli', 'auth', 'tui', 'mcp')); "
        "own = tuple('orberad_triage.' + p for p in ('cli', 'render', 'status', 'digest')); "
        "print([m for m in sys.modules if m.startswith(parts + own)])"
    )
    done = subprocess.run(
        [sys.executable, "-P", "-c", code, str(SRC)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    assert done.stdout.strip() == "[]"
