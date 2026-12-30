"""The linked git worktrees of the repositories agents use: read only, never removed."""

from __future__ import annotations

import os
import time
from collections.abc import Sequence
from typing import Any

from agentctl_core.agents import records as agent_records
from agentctl_core.hosts import inventory, node
from agentctl_core.kernel import config
from agentctl_core.kernel.errors import ActlError
from agentctl_core.model import ids
from agentctl_core.model.types import Agent

from actl_triage import gitrun, homes, runtime
from actl_triage.facts import READ_ACTOR, _said, no_git

LIMIT_REPOS = 50
LIMIT_ROWS = 200
BUDGET_S = 15.0  # past this the counts stay unknown: the caller waits 20 s
NODE_TIMEOUT_S = 20.0


def _common(where: str) -> str:
    if not where or not os.path.isabs(where) or not os.path.isdir(where):
        return ""
    code, out = gitrun.git(where, "rev-parse", "--git-common-dir")
    lines = out.splitlines()
    return os.path.realpath(os.path.join(where, lines[0])) if code == 0 and lines else ""


def _live() -> list[Agent]:
    return [r for r in agent_records.context().store.all() if r.state != "dead"]


def _configured() -> list[str]:
    own = inventory.own()
    listed = config.load(runtime.get().paths).get("projects", [])
    found = [homes.expand(r) for r in runtime.setting("repos")]
    for row in listed if isinstance(listed, list) else []:
        if isinstance(row, dict) and row.get("host") in (None, "", own):
            path = row.get("path")
            if isinstance(path, str) and path:
                found.append(homes.expand(path))
    return found


def repos_here() -> list[str]:
    """Git common directories on this machine, without doubles."""
    found: dict[str, None] = {}
    seen: set[str] = set()
    cwds: list[str] = []
    for rec in _live():
        known = rec.extra.get("git_common")
        if isinstance(known, str) and os.path.isdir(known):
            found[os.path.realpath(known)] = None
        else:
            cwds.append(rec.cwd)
    for where in [*cwds, *_configured()]:
        if len(found) >= LIMIT_REPOS:
            break
        if where not in seen:
            seen.add(where)
            common = _common(where)
            if common:
                found[common] = None
    return list(found)[:LIMIT_REPOS]


def _entries(text: str) -> list[dict[str, Any]]:
    """The blocks of `git worktree list --porcelain`."""
    out: list[dict[str, Any]] = []
    for line in text.splitlines():
        word, _, rest = line.partition(" ")
        if word == "worktree":
            out.append({"path": rest})
        elif out and word:
            out[-1][word] = rest or True
    return out


def _agent_in(path: str, live: Sequence[Agent]) -> str:
    for rec in live:
        cwd = os.path.realpath(rec.cwd) if rec.cwd else ""
        if cwd == path or cwd.startswith(path + os.sep):
            return rec.name or ids.sid(rec.host, rec.key)
    return ""


def _counts(path: str) -> tuple[int | None, int | None, int | None]:
    """(ahead, behind, dirty): None where unknown."""
    ahead = behind = dirty = None
    code, out = gitrun.git(path, "rev-list", "--left-right", "--count", "HEAD...@{upstream}")
    if code == 0 and len(out.split()) == 2:
        ahead, behind = (int(x) for x in out.split())
    code, out = gitrun.status(path)
    if code == 0:
        dirty = len(out.splitlines())
    return ahead, behind, dirty


def _row(entry: dict, repo: str, live: Sequence[Agent], late: bool) -> dict[str, Any]:
    path = entry["path"]
    branch = str(entry.get("branch", "")).removeprefix("refs/heads/")
    known = not late and os.path.isdir(path)
    ahead, behind, dirty = _counts(path) if known else (None, None, None)
    return {
        "host": inventory.own(),
        "repo": repo,
        "path": path,
        "branch": "(detached)" if "detached" in entry else branch,
        "head": str(entry.get("HEAD", ""))[:12],
        "ahead": ahead,
        "behind": behind,
        "dirty": dirty,
        "locked": "locked" in entry,
        "prunable": "prunable" in entry,
        "agent": _agent_in(path, live),
    }


def local_rows() -> list[dict[str, Any]]:
    live = [r for r in _live() if r.host == inventory.own()]
    until = time.monotonic() + BUDGET_S
    rows: list[dict[str, Any]] = []
    for common in repos_here():
        code, out = gitrun.git(common, "worktree", "list", "--porcelain", git_dir=True)
        entries = _entries(out) if code == 0 else []
        if not entries:
            continue
        repo = os.path.basename(entries[0]["path"]).removesuffix(".git")
        for entry in entries[1:]:  # the first is the main checkout
            if len(rows) >= LIMIT_ROWS:
                return rows
            rows.append(_row(entry, repo, live, time.monotonic() > until))
    return rows


def node_op(payload: dict[str, Any]) -> dict[str, Any]:
    """The node op "triage.worktrees". It takes no path: the repositories are those of this
    machine's own records and configuration."""
    return {"worktrees": local_rows(), **no_git()}


def _checked(row: Any, host: str) -> dict[str, Any] | None:
    """A row of another machine, cut to the known fields and types."""
    if not isinstance(row, dict) or not isinstance(row.get("path"), str):
        return None
    out: dict[str, Any] = {"host": host}
    for name in ("repo", "path", "branch", "head", "agent"):
        value = row.get(name)
        out[name] = value[:4096] if isinstance(value, str) else ""
    for name in ("ahead", "behind", "dirty"):
        value = row.get(name)
        out[name] = value if type(value) is int else None
    for name in ("locked", "prunable"):
        out[name] = row.get(name) is True
    return out


def collect(host: str | None = None, all_hosts: bool = False) -> dict[str, Any]:
    own = inventory.own()
    if all_hosts:
        others = [h for h in inventory.hosts() if not h.local and h.mode == "node" and not h.error]
        wanted = [own, *(h.name for h in others)]
    else:
        wanted = [inventory.get(host).name if host else own]
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for name in wanted:
        if name == own:
            if not gitrun.available():
                errors.append({"host": name, "error": f"git is not installed on {name}"})
            rows += local_rows()
            continue
        payload = {"actor": READ_ACTOR}
        try:
            result = node.call(name, "triage.worktrees", payload, timeout=NODE_TIMEOUT_S)
        except ActlError as error:
            errors.append({"host": name, "error": _said(name, error).removeprefix(f"{name}: ")})
            continue
        if result.get("git") is False:
            errors.append({"host": name, "error": f"git is not installed on {name}"})
        found = result.get("worktrees")
        for row in (found if isinstance(found, list) else [])[:LIMIT_ROWS]:
            checked = _checked(row, name)
            if checked:
                rows.append(checked)
    rows.sort(key=lambda r: (r["host"], r["repo"], r["path"]))
    return {"worktrees": rows, "errors": errors}
