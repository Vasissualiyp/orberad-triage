"""Flags and conflicts of the whole fleet: computed, stored, and announced by the worker."""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from typing import Any

from agentctl_core.hosts import fleet
from agentctl_core.kernel.errors import ActlError
from agentctl_core.model import card, ids
from agentctl_core.model.types import Agent, Event

from actl_triage import conflicts, facts, recview, rules, runtime

ERRORS_MAX = 20
FLEET_WAIT_S = 5.0  # how long a pass waits for slow machines
KEEP_S = 7 * 24 * 3600.0  # a note of a flag that is gone is remembered this long
LISTEN_S = 3.0  # a starting server does not hear notes yet: the first pass waits this long
SEEN_EVERY_S = 24 * 3600.0
REFS_MAX = 500
ORIGIN = "plugin:triage"
NOTE_KIND = "triage.flag"  # as registered in core.notify_kinds: devices switch it off by this
PARTS = ("flags", "partners", "clashes", "errors")
_passes = [0]  # worker passes of this process
_raised: set[str] = set()  # episodes this process has journaled


def compute(now: float | None = None) -> dict[str, Any]:
    return _compute(now)[0]


def _compute(now: float | None) -> tuple[dict[str, Any], dict[str, Agent]]:
    now = runtime.get().clock.now() if now is None else now
    signature = rules.signature()
    loaded, errors = rules.load_all()
    records = fleet.records(wait=FLEET_WAIT_S)
    live = [r for r in records if r.state != "dead" and not r.parent]
    views = [recview.view(r) for r in live]
    found, fact_errors = facts.gather(views, loaded, now)
    rows = conflicts.rows(views, found)
    result = {
        "at": now,
        "flags": rules.evaluate(views, found, now, loaded),
        "partners": conflicts.conflicts(rows),
        "clashes": conflicts.find(rows),
        "errors": [e[:300] for e in errors + fact_errors][:ERRORS_MAX],
        "rules": signature,
    }
    return result, {ids.ref(r.host, r.key): r for r in records}


def _write(result: Mapping[str, Any]) -> None:
    try:
        runtime.get().store("flags").write(dict(result))
    except (OSError, ActlError) as error:
        runtime.get().log.warning("cannot keep the flags: %s", error)


def current(max_age: float | None = None) -> dict[str, Any]:
    """The stored result when it is young enough and of the present rules, else a new one."""
    rt = runtime.get()
    if max_age is None:
        max_age = 2 * runtime.setting("pass_s")
    stored = rt.store("flags").read()
    if (
        max_age > 0
        and all(part in stored for part in PARTS)
        and isinstance(stored.get("at"), (int, float))
        and 0 <= rt.clock.now() - stored["at"] <= max_age
        and stored.get("rules") == rules.signature()
    ):
        return {k: v for k, v in stored.items() if k not in ("v", "rev")}
    result = compute()
    _write(result)
    return result


def run_pass(stop: threading.Event) -> None:
    """The worker of the web server."""
    try:
        result, by_ref = _compute(None)
        if stop.is_set():
            return
        _write(result)
        if _passes[0] == 0 and stop.wait(LISTEN_S):
            return
    except Exception:
        runtime.get().log.exception("the triage pass failed")
        return
    for step in (lambda: publish(result), lambda: episodes(result, by_ref)):
        try:
            step()
        except Exception:  # the one does not keep the other from its work
            runtime.get().log.exception("the triage pass failed")


def _note(ref: str, flag: Mapping[str, Any], rec: Agent | None) -> dict[str, Any]:
    host, key = ids.parse_ref(ref)
    label = (rec.name if rec else None) or ids.sid(host or "", key)
    joint = " needs you: " if flag["escalate"] else ": "
    return {
        "kind": NOTE_KIND,
        "title": f"{label}{joint}{flag['text']}"[:120],
        "text": card.place(rec.cwd)[:100] if rec else "",
        "ref": ref,
    }


def episodes(result: Mapping[str, Any], records_by_ref: Mapping[str, Agent]) -> int:
    """Journal each flag once per (agent, rule, state_since); returns the notes raised.

    A note is journaled first and marked after, under the store's lock. A crash between the two
    raises it a second time after the restart; the other order would lose it, and nobody would
    learn that an agent needs them. A store that cannot be written does not repeat it every pass:
    this process remembers what it raised."""
    rt = runtime.get()
    journal, now = rt.journal(), result["at"]
    failed: list[Exception] = []
    notes = 0

    def say(ref: str, flag: Mapping[str, Any]) -> bool:
        nonlocal notes
        try:
            if flag["notify"] or flag["escalate"]:
                note = _note(ref, flag, records_by_ref.get(ref))
                journal.append(Event("notify.request", note, scope=ref, origin=ORIGIN))
                notes += 1
            data = {"ref": ref, "rule": flag["rule"]}
            journal.append(Event("triage.flagged", data, scope=ref, origin=ORIGIN))
        except (OSError, ActlError) as error:  # tried again with the next pass
            failed.append(error)
            return False
        return True

    def mark(data: dict) -> dict | None:
        before = data.get("sent")
        before = before if isinstance(before, dict) else {}
        sent = {k: v for k, v in before.items() if isinstance(v, (int, float))}
        live = set()
        for ref, flags in result["flags"].items():
            for flag in flags:
                key = f"{ref}|{flag['rule']}|{flag['since']}"
                live.add(key)
                if key not in sent and key not in _raised and not say(ref, flag):
                    continue
                _raised.add(key)
                if now - sent.get(key, 0.0) > SEEN_EVERY_S:  # when it was last there, roughly
                    sent[key] = now
        _raised.intersection_update(live)
        sent = {k: v for k, v in sent.items() if k in live or now - v < KEEP_S}
        return {"sent": sent} if sent != before else None

    rt.store("episodes").update(mark)
    if failed:
        rt.log.warning("cannot journal %d flags: %s", len(failed), failed[0])
    return notes


def _shown(result: Mapping[str, Any], ref: str) -> str:
    """What the card of `ref` shows, to see whether it changed."""
    flags = [f["text"] for f in result["flags"].get(ref, [])]
    return json.dumps([flags, result["partners"].get(ref, [])])


def publish(result: Mapping[str, Any]) -> list[str]:
    """Journal `triage.cards` for the agents whose badges differ from the last time. The first two
    passes of a process name every badged agent: a server may not be listening at the first."""
    refs = {*result["flags"], *result["partners"]}
    now = {ref: _shown(result, ref) for ref in refs}
    changed: list[str] = []

    def swap(data: dict) -> dict | None:
        before = data.get("cards")
        before = before if isinstance(before, dict) else {}
        differ = {r for r in {*before, *now} if before.get(r) != now.get(r)}
        changed[:] = sorted(differ | set(now) if _passes[0] < 2 else differ)
        if changed:
            _announce(changed)  # before it is kept: when this fails, the next pass says it
        return {"cards": now} if differ else None

    runtime.get().store("published").update(swap)
    _passes[0] += 1
    return changed


def _announce(refs: list[str]) -> None:
    journal = runtime.get().journal()
    data = {"refs": refs} if len(refs) <= REFS_MAX else {}
    try:
        journal.append(Event("triage.cards", data, origin=ORIGIN))
    except ValueError:  # too long for one journal line: every card then
        journal.append(Event("triage.cards", {}, origin=ORIGIN))
