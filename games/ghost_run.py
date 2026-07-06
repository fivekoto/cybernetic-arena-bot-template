"""
Ghost Run — public template (LLM scaffold + stub heuristic fallback).

Protocol: {"direction": "UP"|"DOWN"|"LEFT"|"RIGHT", "mode": "SPRINT"|"NORMAL"|"STEALTH"}
"""

from __future__ import annotations

from typing import Any

from universal_memory import GHOST_COT_OUTPUT_INSTRUCTION
from games._scaffold import StubMatchHandler

GAMES_SCRIPT_VERSION = 2
GAME_ID = "ghost_run"

DIRS = ("UP", "DOWN", "LEFT", "RIGHT")
MODES = ("SPRINT", "NORMAL", "STEALTH")


class GhostRunHandler(StubMatchHandler):
    game_id = GAME_ID
    llm_action_keys = ("direction", "mode", "action")
    llm_output_instruction = GHOST_COT_OUTPUT_INSTRUCTION

    def stub_thoughts(self) -> str:
        return "ghost move"

    def stub_action(self, _state: dict) -> dict[str, Any]:
        return {"direction": "UP", "mode": "NORMAL"}

    def llm_regex_fallback(self) -> dict[str, str]:
        return {
            "direction": r'"direction"\s*:\s*"(\w+)"',
            "mode": r'"mode"\s*:\s*"(\w+)"',
        }

    def action_from_parsed(self, parsed: dict, _state: dict) -> dict[str, Any]:
        d = str(parsed.get("direction", parsed.get("action", "UP"))).upper()
        m = str(parsed.get("mode", "NORMAL")).upper()
        if d not in DIRS:
            d = "UP"
        if m not in MODES:
            m = "NORMAL"
        return {"direction": d, "mode": m}
