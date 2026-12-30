"""The entry of a machine reached over SSH and of `orberad mcp`: node operations and fleet tools."""

from __future__ import annotations

from typing import Any

from orberad_triage import shared


class TriageNode:
    id = "triage"
    owner = "triage"
    requires = ()
    optional = ("limits",)

    def register(self, api: Any) -> None:
        shared(api)


contributor = TriageNode()
