"""The card field "triage": read from the stored result, never computed."""

from __future__ import annotations

import json
import os
import stat
from typing import Any

from agentctl_core.model import ids
from agentctl_core.model.types import Agent

from actl_triage import runtime

FIELD_ID = "triage"
FILE_MAX = 8 * 1024 * 1024
SHOWN = 5
_cache: dict[str, Any] = {"stamp": None, "flags": {}, "partners": {}}


def _load(path: str) -> None:
    """Read the file again only when it is another one: a stat per card, a parse per change."""
    try:
        info = os.stat(path)
    except OSError:
        _cache.update(stamp=None, flags={}, partners={})
        return
    stamp = (path, info.st_mtime_ns, info.st_size, info.st_ino)
    if stamp == _cache["stamp"]:
        return
    data: Any = {}
    if stat.S_ISREG(info.st_mode) and info.st_size <= FILE_MAX:
        try:
            with open(path, "rb") as handle:
                data = json.loads(handle.read(FILE_MAX))
        except (OSError, ValueError, RecursionError):
            data = {}
    data = data if isinstance(data, dict) else {}
    found = {name: data.get(name) for name in ("flags", "partners")}
    _cache.update(stamp=stamp, **{k: v if isinstance(v, dict) else {} for k, v in found.items()})


def value(rec: Agent) -> dict[str, Any] | None:
    """Flag texts and short ids only: a viewer sees cards, so no path, name or rule is in here."""
    _load(str(runtime.get().paths.plugin_state_dir / "triage" / "flags.json"))
    ref = ids.ref(rec.host, rec.key)
    flags = [{"text": str(f.get("text", ""))[:200]} for f in _cache["flags"].get(ref, [])[:SHOWN]]
    partners = [
        ids.sid(*other.split("/", 1))
        for other in _cache["partners"].get(ref, [])[:SHOWN]
        if "/" in other
    ]
    if not flags and not partners:
        return None
    return {"flags": flags, "conflicts": partners}
