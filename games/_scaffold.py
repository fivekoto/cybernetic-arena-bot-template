"""Shared match lifecycle for public stub handlers — no combat logic."""

from __future__ import annotations

from typing import Any, Callable

from universal_memory import ShortTermMemory, objective_for_game


class StubMatchHandler:
    """
    Base class for arena stub handlers in the public template.
    Subclasses set game_id, stub_thoughts(), and stub_action().
    """

    game_id: str = ""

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

    @staticmethod
    def needs_llm_preflight(mode: str) -> bool:
        return mode == "llm"

    def _reset_match_state(self) -> None:
        self.short_term_memory.clear()

    def stub_thoughts(self) -> str:
        return f"STUB: implement {self.game_id} in games/{self.game_id.replace('cyber_', '')}.py"

    def stub_action(self, _state: dict) -> Any:
        raise NotImplementedError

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
        self.log(
            f"MATCH #{self.match_count} side={self.player_side} vs {packet.get('opponent_id')} | "
            f"[STUB] Replace stub_action() with your brain."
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
        action = self.stub_action(state)
        thoughts = self.stub_thoughts()
        self.short_term_memory.stage(tick, action, thoughts, state, self.player_side)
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
