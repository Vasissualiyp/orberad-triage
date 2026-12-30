"""The service "triage.flags" for other plugins."""

from __future__ import annotations

import copy
from typing import Any

from orberad_triage import runtime

SERVICE_NAME = "triage.flags"
SERVICE_VERSION = "1.0"


class FlagsService:
    def flags(self) -> dict[str, list[dict[str, Any]]]:
        return self._part("flags")

    def conflicts(self) -> dict[str, list[str]]:
        return self._part("partners")

    def _part(self, name: str) -> dict:
        try:
            from orberad_triage import engine

            return copy.deepcopy(engine.current()[name])
        except Exception:
            runtime.get().log.exception("triage.flags failed")
            return {}
