"""
Cyber Tron — public template (LLM scaffold + stub heuristic fallback).

Protocol: direction string "UP" | "DOWN" | "LEFT" | "RIGHT"
"""

from __future__ import annotations

from universal_memory import TRON_COT_OUTPUT_INSTRUCTION
from games._scaffold import StubMatchHandler

GAMES_SCRIPT_VERSION = 2
GAME_ID = "cyber_tron"

DIRS = ("UP", "DOWN", "LEFT", "RIGHT")


class CyberTronHandler(StubMatchHandler):
    game_id = GAME_ID
    llm_action_keys = ("direction", "action")
    llm_output_instruction = TRON_COT_OUTPUT_INSTRUCTION

    def stub_thoughts(self) -> str:
        return "tron vector"

    def stub_action(self, _state: dict) -> str:
        return "UP"

    def llm_regex_fallback(self) -> dict[str, str]:
        return {"direction": r'"direction"\s*:\s*"(\w+)"'}

    def action_from_parsed(self, parsed: dict, _state: dict) -> str:
        d = str(parsed.get("direction", parsed.get("action", "UP"))).upper()
        return d if d in DIRS else "UP"
