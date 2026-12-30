"""Text for the terminal. Every string of the data is cleaned before it is laid out."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agentctl_core.kernel.clock import parse
from agentctl_core.model import ids, state
from agentctl_core.model.card import place
from agentctl_core.model.types import Agent

from actl_triage import digest, status
from actl_triage.safetext import ago, clean, home_path, scrub


def _warnings(errors: list) -> list[str]:
    return [f"⚠ {clean(e)}" for e in errors]


def _columns(rows: list[list[str]], gap: str = "  ") -> list[str]:
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    return [
        gap.join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]


def flags_text(data: Mapping[str, Any], records: Mapping[str, Agent], now: float) -> str:
    rows = []
    for ref, flags in data["flags"].items():
        rec = records.get(ref)
        host, key = ids.parse_ref(ref)
        word = state.word(rec) if rec else ""
        since = parse(rec.state_since) if rec else 0.0
        marks = "  ".join(
            f"⚑ {clean(f['rule'])}: {clean(f['text'])}"
            + (" (notify)" if f.get("notify") else "")
            + (" (escalate)" if f.get("escalate") else "")
            for f in flags
        )
        who = f"{ids.sid(host or '', key)} {clean(rec.name if rec else '') or '-'}"
        project = clean((rec.project or place(rec.cwd)) if rec else "")
        stay = f"{digest.WORDS.get(word, word)} {ago(now - since)}" if since else word or "-"
        rows.append([who, f"{clean(host)} {project}", stay + " ", marks])
    body = _columns(rows) if rows else ["No flags."]
    return "\n".join(body + _warnings(data["errors"]))


def _span(seconds: float) -> str:
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size and seconds % size == 0:
            return f"{int(seconds // size)}{unit}"
    return f"{seconds:g}s"


def _condition(name: str, value: Any) -> str:
    if name in ("for", "output_unchanged"):
        return f"{name}={_span(value)}"
    if isinstance(value, bool):
        return f"{name}={str(value).lower()}"
    text = ",".join(value) if isinstance(value, list) else value
    return f"{name}={clean(text)}"


def rules_text(data: Mapping[str, Any]) -> str:
    if data["errors"]:
        return "\n".join(_warnings(data["errors"]))
    where = home_path(data["file"])
    if not data["rules"]:
        return f"No rules. Write some in {where}; `actl triage rules --example` prints a start."
    out = []
    for rule in data["rules"]:
        when = " ".join(_condition(k, v) for k, v in rule["when"].items())
        marks = "".join(f"  {k}" for k in ("notify", "escalate") if rule[k])
        out.append(f'{clean(rule["name"]):<14} {when:<47} flag "{clean(rule["flag"])}"{marks}')
    inline = any(r["source"] == "settings" for r in data["rules"])
    also = " and settings" if inline else ""
    count = len(data["rules"])
    out.append(f"from {where}{also} ({count} rule{'s' if count != 1 else ''})")
    return "\n".join(out)


def conflicts_text(data: Mapping[str, Any]) -> str:
    out = []
    for clash in data["conflicts"]:
        agents = clash["agents"]
        branch = clash["kind"] == "branch"
        if branch:
            head = f"{clean(clash['repo'])}  branch {clean(clash['branch'])} in "
            head += f"{clash['checkouts']} checkouts"
        else:
            head = f"{home_path(clash['top'])}  one checkout, {len(agents)} agents"
        out.append(f"⚔ {clean(clash['host'])} {head}")
        rows = [
            [
                f"{a['sid']} {clean(a['name']) or '-'}",
                clean(a["state"]),
                home_path(a["cwd"]) if branch else "",
            ]
            for a in agents
        ]
        out += [f"    {line}" for line in _columns(rows)]
    return "\n".join((out or ["No conflicts."]) + _warnings(data["errors"]))


def worktrees_text(data: Mapping[str, Any]) -> str:
    def known(value: Any) -> str:
        return "-" if value is None else str(value)

    rows = [["HOST", "REPO", "WORKTREE", "BRANCH", "AHEAD", "BEHIND", "DIRTY", "AGENT"]]
    for w in data["worktrees"]:
        rows.append(
            [
                clean(w["host"]),
                clean(w["repo"]),
                home_path(w["path"]),
                clean(w["branch"]),
                known(w["ahead"]),
                known(w["behind"]),
                known(w["dirty"]),
                clean(w["agent"]) or "-",
            ]
        )
    out = _columns(rows) if data["worktrees"] else ["No worktrees."]
    errors = [f"⚠ {clean(e['host'])}: {clean(e['error'])}" for e in data["errors"]]
    return "\n".join(out + errors)


def status_text(data: Mapping[str, Any]) -> str:
    return status.text(scrub(dict(data)))


def digest_text(data: Mapping[str, Any], since: str) -> str:
    return digest.text(scrub(dict(data)), clean(since))
