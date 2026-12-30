"""The process-wide handles of the plugin, bound once by the contributor."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentctl_core.kernel.clock import Clock, FakeClock
from agentctl_core.kernel.config import View
from agentctl_core.kernel.journal import Journal
from agentctl_core.kernel.paths import Paths
from agentctl_core.kernel.store import JsonStore

from actl_triage import settings as settings_mod


@dataclass
class Runtime:
    settings: Any  # kernel.config.View: get(dotted, default)
    paths: Paths
    clock: Clock
    log: logging.Logger
    store: Callable[[str], JsonStore]
    journal: Callable[[], Journal]
    services: Any | None = None  # Booted.services, set by attach()
    points: Any | None = None  # Booted.points, set by attach()


_current: list[Runtime] = []


def bind(rt: Runtime) -> None:
    _current[:] = [rt]


def attach(booted: Any) -> None:
    rt = get()
    rt.services, rt.points = booted.services, booted.points


def bound() -> bool:
    return bool(_current)


def get() -> Runtime:
    if not _current:
        raise RuntimeError("triage is not booted")
    return _current[0]


def setting(name: str) -> Any:
    value = get().settings.get(name, settings_mod.DEFAULTS[name])
    return settings_mod.clean_value(name, value)


def for_tests(
    root: Path, values: Mapping[str, Any] | None = None, clock: Clock | None = None
) -> Runtime:
    paths = Paths.from_env({"ACTL_HOME": str(root)})
    clock = clock or FakeClock()
    rt = Runtime(
        settings=View(dict(values or {})),
        paths=paths,
        clock=clock,
        log=logging.getLogger("triage"),
        store=lambda name: JsonStore(
            paths.plugin_state_dir / "triage" / f"{name}.json", clock=clock
        ),
        journal=lambda: Journal(paths.journal_dir, clock=clock),
    )
    bind(rt)
    return rt
