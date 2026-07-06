"""
Grid Hack — public template stub.

Implement your brain here (LLM prompts, grid logic, valid_moves clamping).
Protocol: action = {"actionType": "connect"|"firewall"|"overload"|"pass", "targetX": int, "targetY": int}
See docs/games.md on the hub for rules. Compare with games/gorillas.py for a full reference handler.
"""

from __future__ import annotations

from typing import Any, Callable

from games._scaffold import StubMatchHandler

GAMES_SCRIPT_VERSION = 1
GAME_ID = "grid_hack"


class GridHackHandler(StubMatchHandler):
    """Stub handler — safe pass until you implement territory logic."""

    game_id = GAME_ID

    def stub_thoughts(self) -> str:
        return "STUB: grid_hack — implement connect/firewall/overload"

    def stub_action(self, state: dict) -> dict[str, Any]:
        vm = state.get("valid_moves") or {}
        opts = vm.get("connect_options") or []
        if opts:
            x, y = opts[0]
            return {"actionType": "connect", "targetX": int(x), "targetY": int(y)}
        return {"actionType": "pass", "targetX": 0, "targetY": 0}
