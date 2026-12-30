"""Deterministic status: per project, its agents, conflicts and flags."""

from __future__ import annotations

import difflib
import re
import time
from collections.abc import Mapping, Sequence
from typing import Any

from agentctl_core.hosts import fleet, inventory
from agentctl_core.kernel import config
from agentctl_core.kernel.clock import parse
from agentctl_core.model import ids
from agentctl_core.model.types import Agent, HostRow

from actl_triage import digest, engine, homes, limitlines, recview, runtime, sections
from actl_triage.safetext import ago

ASKED = 160
STRIP = {"the", "run", "runs", "agent", "agents"}
BLOCKING = ("needs_permission", "waiting_input", "error")
QUIET_WORDS = ("done", "idle", "limited", "background")


def norm(text: Any) -> str:
    return re.sub(r"[\s_\-]+", "", str(text or "").lower())


def clean(text: Any, n: int) -> str:
    return " ".join(str(text or "").split())[:n]


def under(path: str, root: str) -> bool:
    return bool(path and root) and (path == root or path.startswith(root.rstrip("/") + "/"))


def project_of(
    path: str, host: str, rows: Sequence[Mapping[str, Any]], own_host: str, home: str
) -> Mapping[str, Any] | None:
    """Longest project path of this machine's `[[projects]]` rows that contains `path`."""
    best, longest = None, -1
    for row in rows:
        if not isinstance(row, Mapping) or (row.get("host") or own_host) != host:
            continue
        root = str(row.get("path") or "")
        if host == own_host and home and (root == "~" or root.startswith("~/")):
            root = home + root[1:]
        root = root.rstrip("/")
        if row.get("name") and root.startswith("/") and under(path, root) and len(root) > longest:
            best, longest = row, len(root)
    return best


def split_targets(targets: Sequence[str]) -> list[str]:
    out = []
    for t in targets or []:
        for part in re.split(r",|\band\b", t):
            words = [w for w in part.split() if w.lower() not in STRIP]
            if words:
                out.append(" ".join(words))
    return out


def project_match(target: str, name: str) -> bool:
    a, b = norm(target), norm(name)
    return bool(a) and (a == b or a in b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8)


def group_name(
    rec: Mapping[str, Any], projects_conf: Sequence[Mapping], own_host: str, home: str
) -> str:
    row = project_of((rec.get("cwd") or "").rstrip("/"), rec["host"], projects_conf, own_host, home)
    return str(row["name"]) if row else (rec.get("place") or "?")


def agent_row(
    r: Mapping[str, Any], flags: Sequence[Mapping], partners: Sequence[str], now: float
) -> dict[str, Any]:
    quiet = r["state"] in QUIET_WORDS
    return dict(
        ref=r["ref"],
        sid=r["sid"],
        name=r.get("name") or "",
        host=r["host"],
        kind=r.get("kind"),
        state=r["state"],
        word=r["word"],
        for_s=max(0, int(now - parse(r.get("state_since")))),
        asked=clean(r.get("label") or r.get("task"), ASKED),
        last_output=clean(r.get("last_output"), ASKED if quiet else 300),
        flags=[{"rule": f["rule"], "text": f["text"]} for f in flags],
        conflicts=[ids.sid(*ref.split("/", 1)) for ref in partners],
    )


def flags_of(agents: Sequence[Mapping[str, Any]]) -> list[str]:
    out = []
    if any(a["state"] in BLOCKING for a in agents):
        out.append("needs you")
    if any(a["state"] == "limited" for a in agents):
        out.append("limited")
    if any(a["conflicts"] for a in agents):
        out.append("conflict")
    if any(a["flags"] for a in agents):
        out.append("flagged")
    return out


def _pick(groups: list[dict], targets: Sequence[str]) -> tuple[list[dict], list[str]]:
    wanted = split_targets(targets)
    if not wanted:
        return groups, []
    picked: list[dict] = []
    unmatched = []
    for t in wanted:
        hit = [
            g
            for g in groups
            if project_match(t, g["name"])
            or any(a["sid"].startswith(t.lower()) for a in g["agents"])
        ]
        if not hit:  # free text: task and last words
            hit = [
                g
                for g in groups
                if any(t.lower() in f"{a['asked']} {a['last_output']}".lower() for a in g["agents"])
            ]
        if hit:
            picked += [g for g in hit if g not in picked]
        else:
            unmatched.append(t)
    return picked, unmatched


def build(  # noqa: PLR0917 - all of it comes from gather()
    records: Sequence[Agent],
    host_rows: Sequence[HostRow],
    result: Mapping[str, Any],
    projects_conf: Sequence[Mapping],
    own_host: str,
    targets: Sequence[str],
    now: float,
    home: str,
) -> dict[str, Any]:
    """Pure: StatusData without the sections' and limits' lines."""
    groups: dict[str, dict[str, Any]] = {}
    for rec in records:
        r = recview.view(rec, shown=True)
        if r["folded"] or r["state"] == "dead":
            continue
        name = group_name(r, projects_conf, own_host, home)
        g = groups.setdefault(name, {"name": name, "hosts": [], "agents": []})
        if r["host"] not in g["hosts"]:
            g["hosts"].append(r["host"])
        flags = result["flags"].get(r["ref"], [])
        g["agents"].append(agent_row(r, flags, result["partners"].get(r["ref"], []), now))
    out = []
    for g in groups.values():
        g["agents"].sort(key=lambda a: (a["state"] not in BLOCKING, a["for_s"]))
        g["flags"] = flags_of(g["agents"])
        g["conflicts"] = sorted({c for a in g["agents"] for c in a["conflicts"]})
        g["extra"] = []
        out.append(g)
    picked, unmatched = _pick(out, targets)
    return {
        "projects": picked,
        "unmatched": unmatched,
        "lines": [],
        "hosts_down": digest.hosts_down(host_rows),
    }


def _add_sections(data: dict[str, Any], targets: Sequence[str], now: float) -> None:
    points = runtime.get().points
    if points is None or sections.POINT not in points.defined():
        return
    ctx = {
        "projects": [
            {
                "name": g["name"],
                "hosts": list(g["hosts"]),
                "cwds": g.pop("_cwds", []),
                "refs": [a["ref"] for a in g["agents"]],
            }
            for g in data["projects"]
        ],
        "targets": list(targets),
        "now": now,
    }
    groups = {g["name"]: g for g in data["projects"]}
    for found in sections.run(points.items(sections.POINT), ctx):
        data["lines"] += found["lines"]
        for name, lines in found["per_project"].items():
            if name in groups:
                groups[name]["extra"] += lines
        for name, flags in found["flags"].items():
            if name in groups:
                have = groups[name]["flags"]
                have += [f for f in flags if f not in have]


def gather(targets: Sequence[str] = (), now: float | None = None) -> dict[str, Any]:
    started = time.monotonic()
    rt = runtime.get()
    now = rt.clock.now() if now is None else now
    records = fleet.records(wait=5.0)
    snapshot = fleet.snapshot()
    result = engine.current()
    projects = config.load(rt.paths).get("projects", [])
    projects = projects if isinstance(projects, list) else []
    home = homes.home()
    data = build(records, snapshot.hosts, result, projects, inventory.own(), targets, now, home)
    cwds = {ids.ref(r.host, r.key): r.cwd for r in records}
    for g in data["projects"]:
        g["_cwds"] = sorted({cwds[a["ref"]] for a in g["agents"] if cwds.get(a["ref"])})
    _add_sections(data, targets, now)
    for g in data["projects"]:
        g.pop("_cwds", None)
    data["lines"] += [f"⚠ {error}" for error in result["errors"]]
    data["limits"] = limitlines.lines(limitlines.snapshot(), now)
    data["generated_in_s"] = round(time.monotonic() - started, 1)
    return data


def text(data: Mapping[str, Any]) -> str:
    """Plain text of gather()'s answer."""
    out = []
    for g in data["projects"]:
        flags = f"  [{', '.join(g['flags'])}]" if g["flags"] else ""
        out.append(f"{g['name']} · {', '.join(g['hosts'])}{flags}")
        for a in g["agents"]:
            name = f" {a['name']}" if a["name"] else ""
            word = digest.WORDS.get(a["word"], a["word"])
            clash = f"  ⚔ {' '.join(a['conflicts'])}" if a["conflicts"] else ""
            flagged = "".join(f"  ⚑ {f['text']}" for f in a["flags"])
            out.append(
                f"  {digest.GLYPHS.get(a['word'], '')} {a['sid']}{name} {word} "
                f"{ago(a['for_s'])}{clash}{flagged}"
            )
            if a["last_output"]:
                out.append(f'     "{a["last_output"]}"')
        out += [f"  {line}" for line in g["extra"]]
    out += data["lines"]
    out += [f"{target}: no match" for target in data["unmatched"]]
    out += [digest.offline_line(d) for d in data["hosts_down"]]
    out += data["limits"]
    return "\n".join(out) or "No agents."
