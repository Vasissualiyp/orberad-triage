"""Shared-checkout conflicts.

`conflicts(records)` is pure; it reads record views with `git` = {top, common, branch}.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def _ref(r: Mapping[str, Any]) -> str:
    return r["ref"]


def _live(r: Mapping[str, Any]) -> bool:
    # the state as people see it: one that is done and was looked at is idle; a dismissed agent
    # and a subagent (`folded`) are in no list
    return r.get("word") not in {"dead", "idle"} and not r.get("folded")


def _top(r: Mapping[str, Any]) -> str:
    return (r.get("git") or {}).get("top") or ""


def conflicts(records: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """Pure: -> {ref: [partner refs]} for live agents of one host sharing a checkout (same git.top)
    or, from different tops, the same repository (git.common) and branch. Cross-host clones never
    clash."""
    by_host: dict[str, list] = {}
    out: dict[str, list[str]] = {}
    for r in records:
        if _live(r) and _top(r):
            by_host.setdefault(r.get("host"), []).append(r)
    for group in by_host.values():
        for a in group:
            ga = a["git"]
            for b in group:
                if a is b:
                    continue
                gb = b["git"]
                same_top = ga["top"] == gb["top"]
                same_branch = (
                    ga.get("common")
                    and ga.get("common") == gb.get("common")
                    and ga.get("branch")
                    and ga.get("branch") == gb.get("branch")
                )
                if same_top or same_branch:
                    out.setdefault(_ref(a), [])
                    if _ref(b) not in out[_ref(a)]:
                        out[_ref(a)].append(_ref(b))
    return {ref: sorted(others) for ref, others in out.items()}


def rows(
    records: Sequence[Mapping[str, Any]], facts: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """The record views that can clash, with their git facts."""
    out = []
    for r in records:
        fact = facts.get(r["ref"]) or {}
        git = {name: fact.get(name) or "" for name in ("top", "common", "branch")}
        row = {**r, "git": git}
        if _live(row) and git["top"]:
            out.append(row)
    return out


def _repo(common: str) -> str:
    """The name of the repository whose common directory this is."""
    path = common.removesuffix("/.git").rstrip("/")
    return path.rsplit("/", 1)[-1].removesuffix(".git")


def find(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The clashes: one checkout with several agents, or one branch in several checkouts."""
    tops: dict[tuple[str, str], list[str]] = {}
    branches: dict[tuple[str, str, str], list[Mapping]] = {}
    for r in rows:
        git = r["git"]
        tops.setdefault((r["host"], git["top"]), []).append(r["ref"])
        if git["common"] and git["branch"]:
            branches.setdefault((r["host"], git["common"], git["branch"]), []).append(r)
    out = [
        {
            "kind": "checkout",
            "host": host,
            "top": top,
            "branch": "",
            "repo": top.rsplit("/", 1)[-1],
            "checkouts": 1,
            "refs": sorted(refs),
        }
        for (host, top), refs in tops.items()
        if len(refs) > 1
    ]
    out += [
        {
            "kind": "branch",
            "host": host,
            "top": "",
            "branch": branch,
            "repo": _repo(common),
            "checkouts": len({r["git"]["top"] for r in members}),
            "refs": sorted(r["ref"] for r in members),
        }
        for (host, common, branch), members in branches.items()
        if len({r["git"]["top"] for r in members}) > 1
    ]
    return sorted(out, key=lambda c: (c["host"], c["kind"], c["top"], c["branch"]))
