"""
Ghost Run — public template stub.

Implement infiltration logic (direction + mode per tick).
Protocol: action = {"direction": "UP"|"DOWN"|"LEFT"|"RIGHT", "mode": "SPRINT"|"NORMAL"|"STEALTH"}
"""

from __future__ import annotations

from typing import Any

from games._scaffold import StubMatchHandler

GAMES_SCRIPT_VERSION = 1
GAME_ID = "ghost_run"


class GhostRunHandler(StubMatchHandler):
    """Stub handler — neutral move until you implement alarm/target routing."""

    game_id = GAME_ID

    def stub_thoughts(self) -> str:
        return "STUB: ghost_run — implement direction/mode"

    def stub_action(self, _state: dict) -> dict[str, Any]:
        return {"direction": "UP", "mode": "NORMAL"}
