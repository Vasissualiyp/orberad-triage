"""What the fleet has been doing, deterministically: structured facts per agent."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from agentctl_core.hosts import fleet
from agentctl_core.kernel.clock import parse
from agentctl_core.model.types import Agent, HostRow

from actl_triage import recview, runtime
from actl_triage.safetext import ago

ACTIVE = {"working", "background", "needs_permission", "waiting_input", "error", "limited"}
QUIET = {"done", "idle", "background", "limited"}
GLYPHS = {
    "working": "▶",
    "waiting_input": "?",
    "needs_permission": "!",
    "done": "✓",
    "idle": "○",
    "error": "✗",
    "limited": "‖",
    "dead": "†",
    "background": "◐",
}
WORDS = {"needs_permission": "needs permission", "waiting_input": "waiting"}


def parse_duration(text: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([mhd])", str(text).strip().lower())
    if not m:
        raise ValueError("duration must look like 90m, 12h or 3d")
    return float(m[1]) * {"m": 60, "h": 3600, "d": 86400}[m[2]]


def clean(text: Any, n: int) -> str:
    return " ".join(str(text or "").split())[-n:]


def build(records: Sequence[Agent], since_s: float, now: float) -> list[dict[str, Any]]:
    """Agents that are active or did something within `since_s`, most recent first."""
    rows = []
    for rec in records:
        r = recview.view(rec, shown=True)
        if r["folded"] or r["state"] == "dead":
            continue
        last = max(parse(r["last_event_at"]), parse(r["last_user_at"]), parse(r["state_since"]))
        if r["state"] not in ACTIVE and now - last > since_s:
            continue
        row = dict(
            ref=r["ref"],
            sid=r["sid"],
            host=r["host"],
            project=r["place"] or "?",
            branch=r["branch"] or "",
            kind=r["kind"],
            model=r["model"] or "",
            state=r["state"],
            word=WORDS.get(r["state"], r["state"]),
            state_for_s=max(0, int(now - parse(r["state_since"]))),
            last_activity_s=max(0, int(now - last)),
            asked=clean(r["label"] or r["task"], 160),
            summary=clean(r["summary"], 300),
            attention=clean(r["attention"], 200),
            last_output=clean(r["last_output"], 300),
        )
        if r["state"] in QUIET:
            row["last_output"] = clean(r["last_output"], 10**6)[:160]
        rows.append(row)
    return sorted(rows, key=lambda x: x["last_activity_s"])


def hosts_down(host_rows: Sequence[HostRow]) -> list[dict[str, Any]]:
    """Machines that could not be reached; a merely old cache (no error) is not down."""
    return [
        {
            "host": d.name,
            "status": str(d.x.get("status") or ""),
            "error": str(d.error),
            "age_s": d.age_s,
        }
        for d in host_rows
        if not d.local and (not d.up or d.stale) and d.error
    ]


def build_v2(
    records: Sequence[Agent], host_rows: Sequence[HostRow], since_s: float, now: float
) -> dict[str, Any]:
    """{"since_s", "counts", "rows", "hosts_down"}: rows by project then most recent first."""
    rows = build(records, since_s, now)
    rows.sort(key=lambda r: (r["project"], r["last_activity_s"]))
    blocked = sum(r["state"] in ("needs_permission", "waiting_input", "error") for r in rows)
    counts = {
        "need_you": blocked,
        "working": sum(r["state"] == "working" for r in rows),
        "background": sum(r["state"] == "background" for r in rows),
    }
    return {
        "since_s": since_s,
        "counts": counts,
        "rows": rows,
        "hosts_down": hosts_down(host_rows),
    }


def gather(since: str = "12h", now: float | None = None) -> dict[str, Any]:
    since_s = parse_duration(since)
    now = runtime.get().clock.now() if now is None else now
    records = fleet.records(wait=5.0)
    return build_v2(records, fleet.snapshot().hosts, since_s, now)


def offline_line(down: dict[str, Any]) -> str:
    seen = f", last seen {ago(down['age_s'])} ago" if down.get("age_s") is not None else ""
    return f"⚠ offline: {down['host']} ({down['status'] or down['error']}{seen})"


def text(data: dict[str, Any], since: str = "12h") -> str:
    """Plain text of a build_v2 dict (grouped per project, plus the offline lines)."""
    rows, counts = data["rows"], data["counts"]
    out = [
        f"{len(rows)} agents active in the last {since}: {counts['need_you']} need you, "
        f"{counts['working']} working, {counts['background']} waiting on background work"
    ]
    last = None
    for r in rows:
        if r["project"] != last:
            out.append(f"{r['project']}:")
            last = r["project"]
        branch = f"@{r['branch']}" if r["branch"] not in ("", "main", "master") else ""
        model = f" {r['model']}" if r["model"] else ""
        out.append(
            f"  {GLYPHS.get(r['state'], '')} {r['sid']} {r['host']}{branch} {r['kind']}{model} "
            f"{r['word']} for {ago(r['state_for_s'])}"
        )
        labels = ("asked", "summary", "attention")
        labels += ("last_output",) if r["state"] in QUIET else ()
        for label in labels:
            if r[label] and not (label == "attention" and r[label] == r.get("last_output")):
                out.append(f"      {label}: {r[label]}")
    out += [offline_line(d) for d in data["hosts_down"]]
    return "\n".join(out)
