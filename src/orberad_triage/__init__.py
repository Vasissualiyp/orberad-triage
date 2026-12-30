"""The Triage plugin: flags by your rules, shared checkouts, and a roll-up of the fleet."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from orberad.kernel.contrib import (
    AssetBundle,
    CardField,
    CliCommand,
    NodeOp,
    NotifyKind,
    SettingsSchema,
    Worker,
)
from orberad.kernel.lazy import lazy

__version__ = "0.1.0"
STATIC = Path(__file__).resolve().parent / "static"


def shared(api: Any) -> None:
    """What every process needs, the node and `orberad mcp` included: standard library only."""
    from orberad_triage import mcp, runtime, sections, service

    runtime.bind(
        runtime.Runtime(
            settings=api.settings,
            paths=api.paths,
            clock=api.clock,
            log=api.log,
            store=api.store,
            journal=api.journal,
        )
    )
    api.on_ready(runtime.attach)
    api.services.provide(service.SERVICE_NAME, service.FlagsService(), version="1.0")
    api.points.define(
        sections.POINT,
        None,
        key="id",
        validate=sections.validate,
        doc="Extra sections of `orberad triage status`: {id, title, build(ctx) -> dict, order}",
    )
    for tool in mcp.tools():
        api.points.contribute("core.mcp_tools", tool)
    for op, target in (("triage.facts", "facts"), ("triage.worktrees", "worktrees")):
        api.points.contribute("core.node_ops", NodeOp(op, lazy(f"orberad_triage.{target}:node_op")))


class Triage:
    id = "triage"
    owner = "triage"
    requires = ()
    optional = ("limits",)

    def register(self, api: Any) -> None:
        from orberad_triage import settings

        shared(api)
        api.points.contribute(
            "core.cli",
            CliCommand(
                "triage",
                "flags, conflicts, worktrees, status and digest of the fleet",
                "orberad_triage.cli:Command",
            ),
        )
        every = settings.clean_value("pass_s", api.settings.get("pass_s", 15))
        if every > 0:
            worker = Worker("triage.flags", run=lazy("orberad_triage.engine:run_pass"), every=every)
            api.points.contribute("core.workers", worker)
        field = CardField(
            "triage", lazy("orberad_triage.cardfield:value"), budget_ms=20, refresh="triage.cards"
        )
        api.points.contribute("core.card_fields", field)
        api.points.contribute("core.notify_kinds", NotifyKind("triage.flag", "Triage flag"))
        api.points.contribute("core.settings", SettingsSchema("triage", "server", settings.SCHEMA))
        bundle = AssetBundle("triage", str(STATIC), entries=("badges.js",), surface="app")
        api.points.contribute("core.assets", bundle)


contributor = Triage()
