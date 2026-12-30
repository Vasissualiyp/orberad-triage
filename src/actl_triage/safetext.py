"""Text of agents, repositories and other machines, made fit for a terminal."""

from __future__ import annotations

import os
import unicodedata
from typing import Any

from agentctl_core.kernel.text import strip_ansi

from actl_triage import homes

# the bidi controls: ALM, LRM, RLM, the embeddings and overrides, the isolates
_BIDI = frozenset(map(chr, (0x61C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A))))
_BREAKS = str.maketrans("\n\r\t", "   ")


def clean(value: Any, n: int | None = None) -> str:
    text = strip_ansi(str(value or "")).translate(_BREAKS)
    text = "".join(
        c for c in text if c not in _BIDI and unicodedata.category(c) not in ("Cc", "Cs")
    )
    text = " ".join(part for part in text.split(" ") if part)
    if n is not None and len(text) > n:
        text = text[: n - 1] + "…"
    return text


def scrub(data: Any) -> Any:
    """`data` with every string in it cleaned, keys included."""
    if isinstance(data, str):
        return clean(data)
    if isinstance(data, dict):
        return {scrub(k): scrub(v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [scrub(item) for item in data]
    return data


def home_path(path: str) -> str:
    home = homes.home()
    text = clean(path)
    if home and (text == home or text.startswith(home + os.sep)):
        return "~" + text[len(home) :]
    return text


def ago(seconds: float) -> str:
    seconds = max(0, seconds)
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86400)}d"
