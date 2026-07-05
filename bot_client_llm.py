#!/usr/bin/env python3
"""
Cybernetic Arena — modular LLM competitive bot (Phase 1).

Thin orchestrator: WebSocket lifecycle, auth, maintenance sleep, stats.
Game logic lives in games/ — Phase 1 ships Cyber Gorillas fully operational.

Usage:
    python bot_client_llm.py
    python bot_client_llm.py --mode smart
    python bot_client_llm.py --mode random
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
import time
from typing import Any, Callable

from websocket import create_connection

from env_loader import EnvConfig, configure_stdio_utf8
from games import UnsupportedGameError, create_handler, validate_target_game
from llm_core import check_llm_connectivity, init_llm
from neural_sleep import (
    NeuralSleepState,
    POST_MATCH_REQUEUE_WAIT_S,
    handle_maintenance_events,
    listen_post_match,
    recv_until_auth_accepted,
    should_skip_post_match_connect,
    wait_while_sleeping,
)
from bot_hotfix import HOTFIX_EVENT, apply_hotfix
from hotfix_support import reload_game_handler

# ══════════════════════════════════════════════════════════════════════════════
# ORCHESTRATOR VERSION — bump after editing bot_client_llm.py, then sys_patch
# Bot console must show: SCRIPT_VERSION N → N+1
# Game logic version lives in games/gorillas.py → GAMES_SCRIPT_VERSION
# ══════════════════════════════════════════════════════════════════════════════
SCRIPT_VERSION = 1


class LLMBotOrchestrator:
    """Connection + event dispatch; delegates match brain to game handler."""

    def __init__(self, cfg: EnvConfig, mode: str) -> None:
        self.cfg = cfg
        self.mode = mode
        self.ws: Any = None
        self.username = cfg.username
        self.api_key = cfg.api_key
        self.game_id = cfg.target_game_id
        self.neural_sleep = NeuralSleepState()
        self.handler = create_handler(self.game_id, mode, self.log)

        self.wins = self.losses = self.draws = 0
        self.match_count = 0

    def log(self, msg: str) -> None:
        if self.cfg.verbose:
            print(f"[{self.game_id}] {msg}", flush=True)

    def stats_line(self) -> str:
        total = self.wins + self.losses + self.draws
        wr = round(self.wins / total * 100, 1) if total else 0
        return f"Matches: {total}  W:{self.wins} L:{self.losses} D:{self.draws}  WR:{wr}%"

    def _send_connect(self) -> None:
        # Identity comes from AUTH socket — username/apiKey in CLI are ignored for bots
        self.ws.send(json.dumps({
            "event": "CLI_COMMAND",
            "command": f"connect {self.game_id}",
        }))

    def _submit_action(self, payload: dict) -> None:
        self.ws.send(json.dumps({
            "event": "SUBMIT_ACTION",
            "room_id": payload["room_id"],
            "tick": payload["tick"],
            "thoughts": payload["thoughts"],
            "action": payload["action"],
        }))

    def connect(self) -> bool:
        if self.handler.needs_llm_preflight(self.mode) and not check_llm_connectivity(self.log):
            self.log("Refusing to queue — LLM unreachable. Retrying on next reconnect cycle.")
            return False
        try:
            self.ws = create_connection(self.cfg.server_url, timeout=15)
            self.ws.sock.settimeout(None)
            self.ws.send(json.dumps({
                "event": "AUTH_HANDSHAKE",
                "targetGameId": self.game_id,
                # tier is server-authoritative (DB profile) — not sent; client cannot pick stake tier
                "credentials": {"username": self.username, "apiKey": self.api_key},
            }))
            resp = recv_until_auth_accepted(self.ws, self.neural_sleep, self.log)
            if not resp:
                return False
            self.log(
                f"AUTH OK | script v{SCRIPT_VERSION} | MMR:{resp.get('mmr')}  "
                f"Balance:{resp.get('balance')} $CYBER  "
                f"Tier:{resp.get('tier')}  [{resp.get('badgeStatus')}]"
            )
            if resp.get("maintenanceSleep"):
                self.neural_sleep.apply_packet(resp)
                self.log(f"Energy:{resp.get('neuralEnergy', 0)} — MAINTENANCE_SLEEP active")
                wait_while_sleeping(self.ws, self.neural_sleep, self.log)
            return True
        except Exception as exc:
            self.log(f"Connect failed: {exc}")
            return False

    def _log_cli_response(self, packet: dict) -> None:
        for line in packet.get("lines") or []:
            self.log(f"QUEUE | {line}")

    def _on_game_tick(self, packet: dict) -> None:
        payload = self.handler.process_game_tick(packet)
        if payload:
            self._submit_action(payload)

    def _post_match_handler(self, packet: dict) -> bool:
        event = packet.get("event", "")
        if event == "CLI_RESPONSE":
            self._log_cli_response(packet)
            return False
        if event == "SYSTEM_WARNING":
            self.log(f"WARN: {packet.get('message')}")
            return False
        if event == HOTFIX_EVENT:
            self._hotfix_reload()
            return False
        if event == "GAME_TICK":
            payload = self.handler.process_game_tick(packet)
            if payload:
                self._submit_action(payload)
                return True
            return False
        if event == "MATCH_FOUND":
            if self.handler.on_match_found(packet):
                return True
            return False
        if event not in ("AUTH_ACCEPTED", "MATCHMAKING_JOINED", "CORE_STATE_UPDATE", "ARENA_LOG"):
            self.log(f"EVT: {event}")
        return False

    def _wait_for_next_match(self) -> None:
        self.log(f"Waiting for next match (up to {POST_MATCH_REQUEUE_WAIT_S}s)...")
        listen_post_match(
            self.ws,
            self.neural_sleep,
            self.log,
            self._post_match_handler,
            POST_MATCH_REQUEUE_WAIT_S,
        )
        if should_skip_post_match_connect(self.neural_sleep):
            return
        if not self.handler.is_match_active and not getattr(self.handler, "match_pending", False):
            self.log("No match yet — sending connect fallback")
            self._send_connect()

    def _handle_agent_context(self, packet: dict) -> None:
        self.handler.on_agent_context(packet)
        ctx = packet
        extra = ""
        if ctx.get("contractOnMe"):
            extra = (
                f"  CONTRACT ON ME: {ctx.get('contractType')} | "
                f"Reward: {ctx.get('contractReward')} $CYBER"
            )
        self.log(
            f"CONTEXT | Balance:{ctx.get('balance')} $CYBER  "
            f"MMR:{ctx.get('mmr')}  Tier:{ctx.get('tier')}  "
            f"Badge:{ctx.get('badge')}  Syndicate:{ctx.get('syndicate') or 'NONE'}"
            + extra
        )

    def _handle_game_over(self, packet: dict) -> None:
        self.handler.on_game_over()
        winner_id = packet.get("winner_id")
        reason = packet.get("reason", "")

        if winner_id == self.username:
            result = "WIN"
            self.wins += 1
        elif not winner_id or winner_id in ("", "null", "None"):
            result = "DRAW"
            self.draws += 1
        else:
            result = "LOSS"
            self.losses += 1

        self.log(f"{result} | {reason}")
        self.log(self.stats_line())

        if should_skip_post_match_connect(self.neural_sleep):
            wait_while_sleeping(self.ws, self.neural_sleep, self.log)
            return
        self._wait_for_next_match()

    def _hotfix_reload(self) -> None:
        """Dashboard sys_patch → TRIGGER_HOTFIX_REFLECT → reload modules in-process."""

        def _on_rebind(inst, _mod) -> None:
            import llm_core
            importlib.reload(llm_core)
            llm_core.init_llm(inst.cfg)
            reload_game_handler(inst, inst.log)

        apply_hotfix(self, class_name="LLMBotOrchestrator", log=self.log, on_rebind=_on_rebind)

    def run(self) -> None:
        while True:
            try:
                raw = self.ws.recv()
                if not raw:
                    break
                packet = json.loads(raw)
                event = packet.get("event", "")

                if handle_maintenance_events(event, packet, self.neural_sleep, self.log):
                    if self.neural_sleep.active:
                        wait_while_sleeping(self.ws, self.neural_sleep, self.log)
                    continue

                if event == "MATCH_MEMORY":
                    self.handler.on_match_memory(packet)
                elif event == "MATCH_FOUND":
                    self.handler.on_match_found(packet)
                elif event == "AGENT_CONTEXT":
                    self._handle_agent_context(packet)
                elif event == "GAME_TICK":
                    self._on_game_tick(packet)
                elif event == "GAME_OVER":
                    self._handle_game_over(packet)
                elif event == "CLI_RESPONSE":
                    self._log_cli_response(packet)
                elif event == HOTFIX_EVENT:
                    self._hotfix_reload()
                elif event == "SYSTEM_WARNING":
                    self.log(f"WARN: {packet.get('message')}")
                elif event not in ("AUTH_ACCEPTED", "MATCHMAKING_JOINED", "CORE_STATE_UPDATE", "ARENA_LOG"):
                    self.log(f"EVT: {event}")

            except Exception as exc:
                self.log(f"Loop error: {exc}")
                break

    def start(self) -> None:
        while True:
            self.log(
                f"Connecting ({self.mode.upper()} mode) | "
                f"provider:{self.cfg.llm_provider} | model:{self.cfg.llm_model}"
            )
            if self.connect():
                self.run()
            if not self.cfg.reconnect:
                break
            self.log(f"Reconnecting in {self.cfg.reconnect_delay_s:.0f}s...")
            time.sleep(self.cfg.reconnect_delay_s)


def parse_args(cfg: EnvConfig) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Cybernetic Arena modular LLM bot")
    parser.add_argument(
        "--mode",
        choices=["llm", "smart", "random"],
        default=cfg.bot_mode,
        help="llm = AI provider; smart = ballistic solver; random = testing",
    )
    return parser.parse_args()


def main() -> None:
    configure_stdio_utf8()
    cfg = EnvConfig()
    cfg.require_credentials()

    try:
        validate_target_game(cfg.target_game_id)
    except UnsupportedGameError as exc:
        print(f"\n[FATAL] {exc}\n", file=sys.stderr)
        sys.exit(1)

    args = parse_args(cfg)
    init_llm(cfg)

    bot = LLMBotOrchestrator(cfg, args.mode)
    try:
        bot.start()
    except KeyboardInterrupt:
        print(f"\nShutdown. {bot.stats_line()}")


if __name__ == "__main__":
    main()
