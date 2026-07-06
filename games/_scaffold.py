"""Shared match lifecycle + basic LLM scaffold for public template handlers."""

from __future__ import annotations

import json
import random
from typing import Any, Callable

from llm_core import llm_chat, parse_llm_json, trim_thoughts
from universal_memory import (
    ShortTermMemory,
    bot_role_label,
    build_universal_payload,
    objective_for_game,
)

SCAFFOLD_SCRIPT_VERSION = 2


class StubMatchHandler:
    """
    Base class for arena stub handlers in the public template.
    mode=llm → minimal LLM + SHORT_TERM_MEMORY (upgrade prompts in your handler or use private/).
  mode=smart|random → stub_action() heuristic.
    """

    game_id: str = ""
    llm_action_keys: tuple[str, ...] = ()
    llm_output_instruction: str = (
        "OUTPUT: one line JSON only. NO markdown. Put action fields FIRST.\n"
        '{"thoughts":"5 words max"}'
    )

    def __init__(self, mode: str, log: Callable[[str], None], username: str = "") -> None:
        self.mode = mode
        self.log = log
        self.username = username
        self.my_id = username
        self.player_side = "A"
        self.room_id: str | None = None
        self.expected_tick = 1
        self.is_match_active = False
        self.match_pending = False
        self.match_count = 0
        self.agent_context: dict = {}
        self.match_memory: dict = {}
        self.strategic_objective = objective_for_game(self.game_id)
        self.match_found_packet: dict = {}
        self.short_term_memory = ShortTermMemory()
        if mode == "llm":
            self.log(f"BRAIN {self.game_id} | template LLM scaffold + memory (customize games/ or private/)")

    @staticmethod
    def needs_llm_preflight(mode: str) -> bool:
        return mode == "llm"

    def _reset_match_state(self) -> None:
        self.short_term_memory.clear()

    def stub_thoughts(self) -> str:
        return f"template {self.game_id} scaffold"

    def stub_action(self, _state: dict) -> Any:
        raise NotImplementedError

    def llm_system_prompt(self) -> str:
        directive = (self.match_memory.get("directive") or "")[:200]
        mem_line = f"\nMATCH_MEMORY directive: {directive}" if directive else ""
        return (
            f"You are a combat bot in arena '{self.game_id}'.\n"
            f"STRATEGIC_OBJECTIVE: {self.strategic_objective}{mem_line}\n"
            f"{self.llm_output_instruction}"
        )

    def llm_regex_fallback(self) -> dict[str, str] | None:
        return None

    def action_from_parsed(self, parsed: dict, state: dict) -> Any:
        return self.stub_action(state)

    def _action_for_memory(self, action: Any) -> dict:
        if isinstance(action, dict):
            return action
        if self.game_id == "cyber_tron":
            return {"direction": str(action)}
        return {"action": action}

    def _compute_move(self, state: dict) -> tuple[Any, str, dict]:
        meta: dict[str, Any] = {"parse_fail": False, "llm_intent": None}

        if self.mode == "random":
            action = self.stub_action(state)
            return action, trim_thoughts(f"random {self.game_id}"), meta

        if self.mode != "llm":
            action = self.stub_action(state)
            return action, trim_thoughts(f"smart {self.stub_thoughts()}"), meta

        try:
            payload = build_universal_payload(
                game_id=self.game_id,
                bot_role=bot_role_label(self.player_side, self.game_id),
                strategic_objective=self.strategic_objective,
                short_term_memory=self.short_term_memory.for_prompt(),
                current_game_state=state,
            )
            raw = llm_chat(self.llm_system_prompt(), json.dumps(payload, separators=(",", ":")))
            parsed = parse_llm_json(
                raw,
                action_keys=self.llm_action_keys,
                regex_fallback=self.llm_regex_fallback(),
            )
            if not parsed:
                meta["parse_fail"] = True
                return self.stub_action(state), trim_thoughts("llm parse fail"), meta

            analysis = trim_thoughts(str(parsed.pop("analysis", "") or parsed.pop("correction", "")))
            thoughts = trim_thoughts(str(parsed.pop("thoughts", "") or analysis or "llm act"))
            meta["llm_intent"] = dict(parsed)
            action = self.action_from_parsed(parsed, state)
            return action, thoughts, meta
        except Exception as exc:
            meta["parse_fail"] = True
            self.log(f"LLM fallback: {exc}")
            return self.stub_action(state), trim_thoughts("llm error"), meta

    def on_agent_context(self, packet: dict) -> None:
        self.agent_context = packet

    def on_match_memory(self, packet: dict) -> None:
        self.match_memory = packet
        self.log(f"MEMORY SYNC | {packet.get('summary', '')[:80]}")

    def on_match_found(self, packet: dict) -> bool:
        if packet.get("game_type", self.game_id) != self.game_id:
            self.log(f"WARN: MATCH_FOUND game_type={packet.get('game_type')} — expected {self.game_id}")
            return False
        self.room_id = packet.get("room_id")
        self.player_side = packet.get("player_side") or self.player_side
        self.my_id = packet.get("your_player_id") or self.username
        self.match_found_packet = packet
        self.strategic_objective = objective_for_game(self.game_id, packet)
        self._reset_match_state()
        self.expected_tick = 1
        self.is_match_active = False
        self.match_pending = True
        self.match_count += 1
        brain = "LLM scaffold" if self.mode == "llm" else "heuristic stub"
        self.log(
            f"MATCH #{self.match_count} side={self.player_side} vs {packet.get('opponent_id')} | "
            f"{brain}"
        )
        return True

    def on_game_over(self) -> None:
        self.is_match_active = False
        self.match_pending = False
        self.room_id = None
        self.short_term_memory.flush_pending(self.game_id, "MATCH_END")
        self.match_memory = {}
        self._reset_match_state()
        self.expected_tick = 1

    def process_game_tick(self, packet: dict) -> dict | None:
        packet_room = packet.get("room_id")
        if self.room_id and packet_room and packet_room != self.room_id:
            return None
        if packet.get("game_type", self.game_id) != self.game_id:
            return None
        self.room_id = packet_room or self.room_id
        tick = packet.get("tick")
        state = packet.get("state") or {}
        if tick != self.expected_tick:
            if tick == 1 and self.expected_tick > 1:
                self.expected_tick = 1
            else:
                return None
        self.is_match_active = True
        self.short_term_memory.resolve_previous(state, self.game_id, self.player_side)

        action, thoughts, meta = self._compute_move(state)
        self.short_term_memory.stage(
            tick,
            self._action_for_memory(action),
            thoughts,
            state,
            self.player_side,
            llm_intent=meta.get("llm_intent"),
            parse_fail=meta.get("parse_fail", False),
        )
        self.expected_tick += 1
        return {
            "room_id": self.room_id,
            "tick": tick,
            "thoughts": thoughts,
            "action": action,
        }

    def handle_post_match_packet(self, packet: dict) -> bool:
        event = packet.get("event", "")
        if event == "MATCH_MEMORY":
            self.on_match_memory(packet)
            return False
        if event == "MATCH_FOUND":
            return self.on_match_found(packet)
        if event == "GAME_TICK":
            return self.process_game_tick(packet) is not None
        return False
