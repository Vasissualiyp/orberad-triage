"""Event-driven triage rules. A rule only ever flags (or notifies/escalates); it never sends text
to an agent."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import math
import os
import stat
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from agentctl_core.kernel.clock import parse

from actl_triage import homes, runtime

PREDICATES = frozenset(
    {
        "state",
        "for",
        "git_dirty",
        "output_unchanged",
        "reset_passed",
        "origin",
        "project",
        "host",
        "background",
    }
)
KEYS = frozenset({"name", "when", "flag", "notify", "escalate"})
FILE_MAX = 256 * 1024
FLAG_MAX = 200
_BOOLS = ("git_dirty", "reset_passed", "background")
_TEXTS = ("origin", "project", "host")
STARTER = """# Triage rules: flag agents that need a look. Rules never send text to an agent.
[[rule]]
name = "idle-dirty"
when = { state = ["done", "idle"], for = "30m", git_dirty = true }
flag = "idle with uncommitted changes"
notify = false

[[rule]]
name = "stuck-working"
when = { state = ["working"], for = "3h", output_unchanged = "45m" }
flag = "working 3h, screen unchanged 45m"

[[rule]]
name = "limit-reset"
when = { state = ["limited"], reset_passed = true }
flag = "limit reset: continue?"
"""


class RuleError(ValueError):
    pass


def duration(value: Any) -> float:
    """'30m' / '3h' / '45s' / '2d' / number of seconds -> seconds."""
    if isinstance(value, bool):
        raise RuleError(f"bad duration: {value!r}")
    text = str(value).strip().lower()
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    try:
        unit = units.get(text[-1:])
        seconds = float(text[:-1]) * unit if unit else float(text)
    except ValueError:
        raise RuleError(f"bad duration: {value!r}") from None
    if not 0 <= seconds < math.inf:  # nan would match always
        raise RuleError(f"bad duration: {value!r}")
    return seconds


def _when(raw: Any, at: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise RuleError(f"{at}: when must be a table")
    when = dict(raw)
    bad = set(when) - PREDICATES
    if bad:
        raise RuleError(f"{at}: unknown predicate '{sorted(bad)[0]}'")
    for k in ("for", "output_unchanged"):
        if k in when:
            try:
                when[k] = duration(when[k])
            except RuleError as error:
                raise RuleError(f"{at}: {error}") from None
    if "state" in when:
        state = when["state"]
        when["state"] = [state] if isinstance(state, str) else state
        if not isinstance(when["state"], list) or not all(
            isinstance(s, str) for s in when["state"]
        ):
            raise RuleError(f"{at}: state must be a state or a list of states")
    for k in _BOOLS:
        if k in when and not isinstance(when[k], bool):
            raise RuleError(f"{at}: {k} must be true or false")
    for k in _TEXTS:
        if k in when and not isinstance(when[k], str):
            raise RuleError(f"{at}: {k} must be a string")
    return when


def compile_rules(rules: Sequence[Any], source: str = "settings") -> list[dict[str, Any]]:
    out = []
    for i, raw in enumerate(rules):
        at = f"{source}: rule {i}"
        if not isinstance(raw, Mapping):
            raise RuleError(f"{at}: not a table")
        unknown = set(raw) - KEYS
        if unknown:
            raise RuleError(f"{at}: unknown key '{sorted(unknown)[0]}'")
        when = _when(raw.get("when") or {}, at)
        flag = raw.get("flag")
        if not flag:
            raise RuleError(f"{at}: flag text required")
        if not isinstance(flag, str) or len(flag) > FLAG_MAX:
            raise RuleError(f"{at}: flag must be a text of 1-{FLAG_MAX} characters")
        for k in ("notify", "escalate"):
            if not isinstance(raw.get(k, False), bool):
                raise RuleError(f"{at}: {k} must be true or false")
        out.append(
            {
                "name": str(raw.get("name") or f"rule{i}")[:80],
                "when": when,
                "flag": flag,
                "notify": raw.get("notify", False),
                "escalate": raw.get("escalate", False),
                "source": source,
            }
        )
    return out


def rules_path() -> Path:
    chosen = runtime.setting("rules_file")
    if chosen:
        return Path(homes.expand(chosen) or chosen)
    return runtime.get().paths.config_dir / "triage.toml"


def _read(path: Path) -> bytes | None:
    """The bytes of a regular file of bounded size; None when there is no file."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise RuleError(f"{path}: {error.strerror}") from None
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise RuleError(f"{path}: not a regular file")
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(FILE_MAX + 1)
    if len(data) > FILE_MAX:
        raise RuleError(f"{path}: larger than {FILE_MAX} bytes")
    return data


def load(path: Path | None = None) -> list[dict[str, Any]]:
    """Parse the rule table; a missing file is no rules, a bad one raises ValueError."""
    path = Path(path) if path else rules_path()
    if not path.is_absolute():
        raise RuleError(f"{path}: rules_file must be absolute, or ~/ with HOME set")
    raw = _read(path)
    if raw is None:
        return []
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError) as error:
        raise RuleError(f"{path}: {error}") from None
    rules = data.get("rule") or []
    if not isinstance(rules, list):
        raise RuleError(f"{path}: rule must be an array of tables ([[rule]])")
    return compile_rules(rules, str(path))


def load_all() -> tuple[list[dict[str, Any]], list[str]]:
    """(rules, errors): the settings' rules, then the file's. With any error, no rule applies."""
    try:
        inline = runtime.get().settings.get("rule", [])
        if not isinstance(inline, (list, tuple)):
            raise RuleError("settings: rule must be an array of tables")
        found = compile_rules(inline, "settings") + load()
        seen: set[str] = set()
        for rule in found:
            if rule["name"] in seen:
                raise RuleError(f"rule name '{rule['name']}' is used twice")
            seen.add(rule["name"])
    except RuleError as error:
        return [], [str(error)]
    return found, []


def signature() -> str:
    """Changes when the rules in the settings or in the file change."""
    inline = runtime.get().settings.get("rule", [])
    digest = hashlib.sha256(json.dumps(inline, sort_keys=True, default=str).encode())
    try:
        digest.update(_read(rules_path()) or b"")
    except RuleError as error:
        digest.update(str(error).encode())
    return digest.hexdigest()


def _in_state(rec: Mapping[str, Any], when: Mapping[str, Any], now: float) -> bool:
    if "state" in when and rec.get("state") not in when["state"]:
        return False
    return not ("for" in when and max(0.0, now - parse(rec.get("state_since"))) < when["for"])


def _reset_passed(rec: Mapping[str, Any], now: float) -> bool:
    at = (rec.get("limit") or {}).get("reset_at")
    if at in (None, ""):
        return False
    try:
        at = float(at)
    except (TypeError, ValueError):
        at = parse(at)
    return bool(at) and at <= now


def _match(
    rec: Mapping[str, Any], when: Mapping[str, Any], fact: Mapping[str, Any], now: float
) -> bool:
    if not _in_state(rec, when, now):
        return False
    if "git_dirty" in when and fact.get("dirty") is not when["git_dirty"]:
        return False
    if "output_unchanged" in when and (
        fact.get("output_unchanged_s") is None
        or fact["output_unchanged_s"] < when["output_unchanged"]
    ):
        return False
    if "reset_passed" in when and _reset_passed(rec, now) is not when["reset_passed"]:
        return False
    if "origin" in when and (rec.get("origin") or "") != when["origin"]:
        return False
    if "project" in when and not fnmatch.fnmatch(rec.get("project") or "", when["project"]):
        return False
    if "host" in when and rec.get("host") != when["host"]:
        return False
    return not ("background" in when and bool(rec.get("background")) != when["background"])


def evaluate(
    records: Sequence[Mapping[str, Any]],
    facts: Mapping[str, Mapping[str, Any]],
    now: float,
    rules: Sequence[Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Pure: -> {ref: [flag]} for record views; dead agents and subagents are never flagged."""
    found: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        if rec.get("state") == "dead" or rec.get("parent"):
            continue
        for rule in rules:
            if _match(rec, rule["when"], (facts or {}).get(rec["ref"]) or {}, now):
                found.setdefault(rec["ref"], []).append(
                    {
                        "rule": rule["name"],
                        "text": rule["flag"],
                        "since": parse(rec.get("state_since")) or None,
                        "notify": rule["notify"],
                        "escalate": rule["escalate"],
                    }
                )
    return found
