"""Git facts and output age of agents' directories: here by git, elsewhere by a node op."""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Mapping, Sequence
from typing import Any

from agentctl_core.agents import records as agent_records
from agentctl_core.hosts import inventory, node
from agentctl_core.kernel.errors import ActlError, Refused
from agentctl_core.model import ids

from actl_triage import gitrun, runtime
from actl_triage.conflicts import _live
from actl_triage.rules import _in_state

READ_ACTOR = {"surface": "plugin:triage", "human": False, "agent": None, "role": "viewer"}
KEYS_MAX = 500
NODE_TIMEOUT_S = 10.0
NODE_BUDGET_S = 8.0  # a node op stops asking git here: the caller gives up soon after
_UNKNOWN = {"top": "", "common": "", "branch": ""}


def git_dirty(cwd: str) -> bool | None:
    code, out = gitrun.status(cwd, "-uno")
    return bool(out.strip()) if code == 0 else None


def local_git(cwd: str, want_dirty: bool) -> dict[str, Any]:
    out: dict[str, Any] = {**_UNKNOWN, "dirty": None}
    if not cwd or not os.path.isabs(cwd) or not os.path.isdir(cwd):
        return out
    base = ("rev-parse", "--show-toplevel", "--git-common-dir")
    code, text = gitrun.git(cwd, *base, "--abbrev-ref", "HEAD")
    if code > 0:  # no commit yet: there is no HEAD to name
        code, text = gitrun.git(cwd, *base)
    lines = text.splitlines()
    if code != 0 or len(lines) < 2:
        return out
    out["top"] = lines[0]
    out["common"] = os.path.realpath(os.path.join(cwd, lines[1]))
    branch = lines[2] if len(lines) > 2 else ""
    out["branch"] = "" if branch == "HEAD" else branch  # detached: not a branch two can share
    if want_dirty:
        out["dirty"] = git_dirty(cwd)
    return out


def _fresh(entry: Mapping[str, Any] | None, now: float, ttl: float) -> bool:
    return bool(entry) and 0 <= now - entry.get("at", 0.0) < ttl


def gather(
    records: Sequence[Mapping[str, Any]], rules: Sequence[Mapping[str, Any]], now: float
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Facts of the live record views. Git is asked for the top, common directory and branch
    (conflicts need them, and agents that cannot clash have none) and for changes only where a
    rule could match by state/for. Cached per (ref, state_since)."""
    rt = runtime.get()
    store = rt.store("facts")
    cache = store.read()
    ttl = runtime.setting("fact_ttl_s")
    own, has_git = inventory.own(), gitrun.available()
    facts: dict[str, dict[str, Any]] = {}
    keep: dict[str, dict[str, Any]] = {}
    ask: dict[str, list[tuple[Mapping[str, Any], dict[str, Any], bool]]] = {}
    for rec in records:
        ref = rec["ref"]
        wanted = [r["when"] for r in rules if _in_state(rec, r["when"], now)]
        old = cache.get("items", {}).get(ref) or {}
        since = rec.get("state_since")
        entry = dict(old) if old.get("since") == since else {"since": since}
        keep[ref] = entry
        want_dirty = any("git_dirty" in w for w in wanted)
        if any("output_unchanged" in w for w in wanted):
            text = (rec.get("last_output") or "").encode(errors="replace")
            digest = hashlib.sha1(text, usedforsecurity=False)
            if entry.get("out_hash") != digest.hexdigest():
                entry["out_hash"], entry["out_since"] = digest.hexdigest(), now
        if not _live(rec) and not want_dirty:
            continue
        git = entry.get("git")
        stale = not _fresh(git, now, ttl) or git.get("cwd") != rec.get("cwd")
        if stale:
            entry.pop("git", None)
            entry.pop("dirty", None)
        if stale or (want_dirty and not _fresh(entry.get("dirty"), now, ttl)):
            if rec["host"] != own:
                ask.setdefault(rec["host"], []).append((rec, entry, want_dirty))
            elif has_git:  # else nothing is kept: another program here may well find git
                _keep(entry, rec, local_git(rec.get("cwd") or "", want_dirty), want_dirty, now)
    errors, failed = _remote(ask, cache.get("hosts", {}), now, ttl)
    if not has_git:
        errors.insert(0, f"git is not installed on {own}")
    for rec in records:
        entry = keep[rec["ref"]]
        out_since = entry.get("out_since")
        wanted_out = out_since is not None and any(
            "output_unchanged" in r["when"] and _in_state(rec, r["when"], now) for r in rules
        )
        facts[rec["ref"]] = {
            **_UNKNOWN,
            **{k: v for k, v in entry.get("git", {}).items() if k in _UNKNOWN},
            "dirty": entry.get("dirty", {}).get("val"),
            "output_unchanged_s": max(0, int(now - out_since)) if wanted_out else None,
        }
    try:
        store.write({"items": keep, "hosts": failed})
    except (OSError, ActlError) as error:
        rt.log.warning("cannot keep the facts: %s", error)
    return facts, errors


def _keep(
    entry: dict[str, Any], rec: Mapping, found: Mapping, want_dirty: bool, now: float
) -> None:
    entry["git"] = {"at": now, "cwd": rec.get("cwd"), **{k: found[k] for k in _UNKNOWN}}
    if want_dirty:
        entry["dirty"] = {"at": now, "val": found["dirty"]}


def _checked(found: Any) -> dict[str, Any]:
    """What another machine said, cut to the known fields and types."""
    found = found if isinstance(found, dict) else {}
    out: dict[str, Any] = {}
    for name, size in (("top", 4096), ("common", 4096), ("branch", 250)):
        value = found.get(name)
        out[name] = value[:size] if isinstance(value, str) else ""
    out["dirty"] = found["dirty"] if isinstance(found.get("dirty"), bool) else None
    return out


def _remote(
    ask: Mapping[str, list], before: Mapping[str, Any], now: float, ttl: float
) -> tuple[list[str], dict[str, Any]]:
    """One call per machine. A machine that failed is left alone until the fact time is over."""
    errors: list[str] = []
    failed = {h: e for h, e in before.items() if _fresh(e, now, ttl)}
    errors += [e["error"] for h, e in sorted(failed.items()) if h in ask]
    for host, wanted in sorted(ask.items()):
        if host in failed:
            continue
        for start in range(0, len(wanted), KEYS_MAX):
            part = wanted[start : start + KEYS_MAX]
            payload = {
                "keys": [rec["key"] for rec, _e, _d in part],
                "dirty": [rec["key"] for rec, _e, dirty in part if dirty],
                "actor": READ_ACTOR,
            }
            try:
                result = node.call(host, "triage.facts", payload, timeout=NODE_TIMEOUT_S)
            except ActlError as error:
                text = _said(host, error)
                errors.append(text)
                failed[host] = {"at": now, "error": text}
                break
            if result.get("git") is False:
                errors.append(f"git is not installed on {host}")
                failed[host] = {"at": now, "error": errors[-1]}
                break  # keep nothing, so that it is said again while it lasts
            found = result.get("facts")
            found = found if isinstance(found, dict) else {}
            for rec, entry, dirty in part:
                _keep(entry, rec, _checked(found.get(rec["key"])), dirty, now)
    return errors, failed


def _said(host: str, error: ActlError) -> str:
    if isinstance(error, Refused) and error.code == "unsupported":
        return f"{host}: triage is not installed there"
    status = getattr(error, "extra", {}).get("status")
    code = getattr(error, "code", type(error).__name__)
    return f"{host}: {code} ({status})" if status else f"{host}: {code}"


def node_op(payload: dict[str, Any]) -> dict[str, Any]:
    """The node op "triage.facts". The directory is the record's own, never one of the payload."""
    keys = payload.get("keys")
    dirty = payload.get("dirty")
    dirty = {k for k in dirty if isinstance(k, str)} if isinstance(dirty, list) else set()
    store = agent_records.context().store
    out: dict[str, Any] = {}
    until = time.monotonic() + NODE_BUDGET_S
    for key in (keys if isinstance(keys, list) else [])[:KEYS_MAX]:
        if not isinstance(key, str) or not ids.valid_key(key) or time.monotonic() > until:
            continue
        rec = store.get(key)
        if rec is not None:
            out[key] = local_git(rec.cwd, key in dirty)
    return {"facts": out, **no_git()}


def no_git() -> dict[str, bool]:
    """What a node op adds on a machine without git, for the caller to say so."""
    return {} if gitrun.available() else {"git": False}
