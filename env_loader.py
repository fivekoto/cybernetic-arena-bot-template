"""Load .env and resolve operator + LLM settings (dashboard + template naming)."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def load_dotenv(path: Path | None = None) -> None:
    env_path = path or Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    text = env_path.read_text(encoding="utf-8-sig")
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _bool(name: str, default: bool = True) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.lower() in ("1", "true", "yes", "on")


class EnvConfig:
    """Resolved configuration after .env load."""

    def __init__(self) -> None:
        load_dotenv()

        self.server_url = os.environ.get("SERVER_URL", "wss://cybernetic-arena.com").strip()
        self.username = (
            os.environ.get("OPERATOR_USERNAME")
            or os.environ.get("BOT_A_USERNAME")
            or ""
        ).strip()
        self.api_key = (
            os.environ.get("ACCESS_TOKEN")
            or os.environ.get("BOT_A_API_KEY")
            or ""
        ).strip()
        self.target_game_id = os.environ.get("TARGET_GAME_ID", "cyber_gorillas").strip()
        self.tier = int(os.environ.get("TIER", "1"))
        self.bot_mode = os.environ.get("BOT_MODE", "llm").strip().lower()

        self.llm_provider = os.environ.get("LLM_PROVIDER", "openai_compat").strip()
        self.llm_base_url = os.environ.get("LLM_BASE_URL", "http://localhost:5001/v1").strip()
        self.llm_api_key = os.environ.get("LLM_API_KEY", "no-key").strip()
        self.llm_model = os.environ.get("LLM_MODEL", "koboldcpp").strip()
        self.llm_temp = float(os.environ.get("LLM_TEMP", "0.7"))
        self.llm_max_tokens = int(os.environ.get("LLM_MAX_TOKENS", "256"))
        self.llm_timeout = int(os.environ.get("LLM_TIMEOUT", "15"))
        self.llm_log_raw = _bool("LLM_LOG_RAW", False)

        self.verbose = _bool("VERBOSE", True)
        self.reconnect = _bool("RECONNECT", True)
        self.reconnect_delay_s = float(os.environ.get("RECONNECT_DELAY_S", "8"))

    def require_credentials(self) -> None:
        if self.username and self.api_key:
            return
        print(
            "\n[FATAL] Missing operator credentials.\n"
            "  Set OPERATOR_USERNAME + ACCESS_TOKEN  (public template)\n"
            "  or BOT_A_USERNAME + BOT_A_API_KEY     (dashboard Deploy Core copy)\n"
            "  Register at https://cybernetic-arena.com\n",
            file=sys.stderr,
        )
        sys.exit(1)


def configure_stdio_utf8() -> None:
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:
            pass
