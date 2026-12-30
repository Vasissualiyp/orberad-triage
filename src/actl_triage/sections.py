"""The point "triage.sections": extra lines of the status from other plugins."""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from typing import Any

from agentctl_core.kernel.errors import PointError

POINT = "triage.sections"
BUDGET_S = 5.0
TEXT_MAX = 300
LINES_MAX = 50
GROUPS_MAX = 100


def validate(item: Any, owner: str) -> None:
    def text(name: str) -> bool:
        value = item.get(name)
        return isinstance(value, str) and 0 < len(value) <= 60

    order = item.get("order", 100) if isinstance(item, dict) else None
    if not (isinstance(item, dict) and text("id") and text("title")):
        raise PointError(f"{POINT}: {owner}: an item needs id and title (1-60 characters)")
    if not callable(item.get("build")):
        raise PointError(f"{POINT}: {owner}: build must be callable")
    if isinstance(order, bool) or not isinstance(order, int):
        raise PointError(f"{POINT}: {owner}: order must be an integer")


def _lines(value: Any) -> list[str]:
    items = value if isinstance(value, (list, tuple)) else []
    return [str(v)[:TEXT_MAX] for v in items[:LINES_MAX]]


def _groups(value: Any) -> dict[str, list[str]]:
    items = list(value.items())[:GROUPS_MAX] if isinstance(value, dict) else []
    return {str(name): _lines(found) for name, found in items}


def _one(item: dict, ctx: dict, budget_s: float) -> dict[str, Any]:
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["answer"] = item["build"](ctx)
        except Exception as error:  # another plugin's code
            box["error"] = str(error)[:100] or type(error).__name__

    started = time.monotonic()
    thread = threading.Thread(target=work, daemon=True, name=f"section-{item['id']}")
    thread.start()
    thread.join(max(0.0, budget_s - (time.monotonic() - started)))
    error = box.get("error")
    if thread.is_alive():
        error = f"no answer within {budget_s:g} s"
    answer = box.get("answer")
    if error is None and not isinstance(answer, dict):
        error = "gave no table"
    out = {"id": item["id"], "title": item["title"], "error": error}
    if error:
        lines = [f"{item['title']}: unavailable ({error})"]
        return {**out, "per_project": {}, "lines": lines, "flags": {}}
    return {
        **out,
        "per_project": _groups(answer.get("per_project")),
        "lines": _lines(answer.get("lines")),
        "flags": _groups(answer.get("flags")),
    }


def run(items: Sequence[dict], ctx: dict, budget_s: float = BUDGET_S) -> list[dict[str, Any]]:
    ordered = sorted(items, key=lambda i: (i.get("order", 100), i["id"]))
    return [_one(item, ctx, budget_s) for item in ordered]
