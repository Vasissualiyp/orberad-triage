"""Usage limit lines, when a plugin provides the service "limits.windows"."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from orberad_triage import runtime
from orberad_triage.safetext import ago, clean


def _window(window: Mapping[str, Any], now: float) -> str:
    text = f"{clean(window['label'], 20)} {int(window['used_percent'])}%"
    resets = window.get("resets_at")
    if isinstance(resets, (int, float)) and resets > now:
        text += f" (resets in {ago(resets - now)})"
    return text


def lines(snapshot: Mapping[str, Any] | None, now: float) -> list[str]:
    out = []
    try:
        for tool in (snapshot or {}).get("tools", []):
            windows = [_window(w, now) for w in tool["windows"]]
            if windows:
                stale = " (stale)" if tool.get("stale") else ""
                out.append(f"{clean(tool['label'], 40)}: {' · '.join(windows)}{stale}")
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return []
    return out


def snapshot() -> dict | None:
    try:
        services = runtime.get().services
        provider = services.get("limits.windows", ">=1,<2") if services else None
        return provider.snapshot() if provider else None
    except Exception:
        runtime.get().log.warning("limits.windows failed", exc_info=True)
        return None
