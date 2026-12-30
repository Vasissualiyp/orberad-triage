"""The settings of `[plugins.triage]`: defaults, the schema and the cleaning of values."""

from __future__ import annotations

import math
from typing import Any

DEFAULTS: dict[str, Any] = {
    "rules_file": "",
    "rule": [],
    "pass_s": 15.0,
    "git_timeout_s": 2.0,
    "fact_ttl_s": 60.0,
    "repos": [],
}

# rules_file, rule and repos name what is read: the config files only, never the web page.
# Every value is read when a process starts.
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "rules_file": {
            "type": "string",
            "default": "",
            "title": "Rules file",
            "description": "Empty: triage.toml in the config directory.",
            "x-file-only": True,
        },
        "rule": {
            "type": "array",
            "items": {"type": "object"},
            "default": [],
            "title": "Rules in the config files",
            "x-file-only": True,
        },
        "repos": {
            "type": "array",
            "items": {"type": "string"},
            "default": [],
            "title": "Extra repositories for worktrees",
            "x-file-only": True,
        },
        "pass_s": {
            "type": "number",
            "default": 15,
            "title": "Seconds between passes (0: none)",
            "x-restart": True,
        },
        "git_timeout_s": {
            "type": "number",
            "default": 2,
            "title": "Time limit of a git call (seconds)",
            "x-restart": True,
        },
        "fact_ttl_s": {
            "type": "number",
            "default": 60,
            "title": "Seconds a git fact is reused",
            "x-restart": True,
        },
    },
}

_LIMITS = {"pass_s": (5.0, 3600.0), "git_timeout_s": (0.5, 30.0), "fact_ttl_s": (5.0, 3600.0)}


def clean_value(name: str, value: Any) -> Any:
    """The value in force: numbers clamped, a value of the wrong type replaced by the default."""
    default = DEFAULTS[name]
    if name in _LIMITS:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or math.isnan(value):
            return default
        low, high = _LIMITS[name]
        if name == "pass_s" and value <= 0:
            return 0.0
        return float(min(high, max(low, value)))
    if name == "rules_file":
        return value if isinstance(value, str) else default
    if not isinstance(value, (list, tuple)):
        return list(default)
    wanted = str if name == "repos" else dict
    return [item for item in value if isinstance(item, wanted)]
