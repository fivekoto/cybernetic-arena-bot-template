"""
Cyber Tron — public template stub.

Implement trail survival logic.
Protocol: action is a direction string: "UP" | "DOWN" | "LEFT" | "RIGHT"
"""

from __future__ import annotations

from games._scaffold import StubMatchHandler

GAMES_SCRIPT_VERSION = 1
GAME_ID = "cyber_tron"


class CyberTronHandler(StubMatchHandler):
    """Stub handler — always UP until you implement trail AI."""

    game_id = GAME_ID

    def stub_thoughts(self) -> str:
        return "STUB: cyber_tron — implement direction"

    def stub_action(self, _state: dict) -> str:
        return "UP"
