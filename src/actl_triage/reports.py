"""The data of `flags`, `rules` and `conflicts`, for the command and the fleet tools."""

from __future__ import annotations

from typing import Any

from agentctl_core.hosts import fleet
from agentctl_core.model import ids, state
from agentctl_core.model.types import Agent

from actl_triage import engine, rules


def records_by_ref() -> dict[str, Agent]:
    return {ids.ref(r.host, r.key): r for r in fleet.records(wait=5.0)}


def flags() -> dict[str, Any]:
    result = engine.current()
    return {"at": result["at"], "flags": result["flags"], "errors": result["errors"]}


def rules_data() -> dict[str, Any]:
    found, errors = rules.load_all()
    return {"file": str(rules.rules_path()), "rules": found, "errors": errors}


def _agent(ref: str, rec: Agent | None) -> dict[str, Any]:
    host, key = ids.parse_ref(ref)
    return {
        "ref": ref,
        "sid": ids.sid(host or "", key),
        "name": (rec.name or "") if rec else "",
        "state": state.word(rec) if rec else "",
        "cwd": rec.cwd if rec else "",
    }


def conflicts() -> dict[str, Any]:
    result = engine.current()
    records = records_by_ref()
    found = [
        {**clash, "agents": [_agent(ref, records.get(ref)) for ref in clash["refs"]]}
        for clash in result["clashes"]
    ]
    return {"conflicts": found, "errors": result["errors"]}
