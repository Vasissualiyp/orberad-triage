"""`~/` by HOME of the environment only: without HOME nothing is looked up in the account."""

from __future__ import annotations

import os


def home() -> str:
    return os.environ.get("HOME", "").rstrip("/")


def expand(path: str) -> str:
    """ "~" and "~/..." with HOME; "" when there is no HOME, or for another account's "~name"."""
    if not path.startswith("~"):
        return path
    if (path == "~" or path.startswith("~/")) and home():
        return home() + path[1:]
    return ""
