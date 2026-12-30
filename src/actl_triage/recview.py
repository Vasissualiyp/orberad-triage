"""A record as the plain mapping that rules, conflicts, status and digest read."""

from __future__ import annotations

from typing import Any

from agentctl_core.model import ids, state
from agentctl_core.model.card import place
from agentctl_core.model.types import Agent

_FIELDS = (
    "key",
    "host",
    "kind",
    "model",
    "name",
    "label",
    "task",
    "summary",
    "attention",
    "branch",
    "cwd",
    "project",
    "origin",
    "background",
    "last_output",
    "last_event_at",
    "last_user_at",
    "state_since",
    "parent",
)


def view(rec: Agent, *, shown: bool = False) -> dict[str, Any]:
    """`state` is the stored state, or with `shown` the word people see (idle, background).
    `folded`: a subagent or a dismissed agent, which lists leave out."""
    out: dict[str, Any] = {name: getattr(rec, name) for name in _FIELDS}
    out["ref"] = ids.ref(rec.host, rec.key)
    out["sid"] = ids.sid(rec.host, rec.key)
    out["word"] = state.word(rec)
    out["state"] = out["word"] if shown else rec.state
    out["place"] = rec.project or place(rec.cwd)
    out["folded"] = bool(rec.parent) or state.dismissed(rec)
    out["limit"] = {"reset_at": rec.limit.reset_at} if rec.limit else None
    return out
