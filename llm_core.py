"""Generic LLM transport + JSON extraction (game-agnostic)."""

from __future__ import annotations

import json
import re
from typing import Any

from env_loader import EnvConfig

_cfg: EnvConfig | None = None
_openai_client = None
_anthropic_client = None


def init_llm(cfg: EnvConfig) -> None:
    global _cfg
    _cfg = cfg


def _get_openai_client():
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("openai package not installed. Run: pip install openai") from exc
    assert _cfg is not None
    return OpenAI(base_url=_cfg.llm_base_url, api_key=_cfg.llm_api_key)


def _get_anthropic_client():
    try:
        import anthropic
    except ImportError as exc:
        raise RuntimeError("anthropic package not installed. Run: pip install anthropic") from exc
    assert _cfg is not None
    return anthropic.Anthropic(api_key=_cfg.llm_api_key)


def llm_chat(system: str, user: str) -> str:
    """Send a chat request to the configured provider. Returns raw string response."""
    global _openai_client, _anthropic_client
    assert _cfg is not None

    if _cfg.llm_provider == "anthropic":
        if _anthropic_client is None:
            _anthropic_client = _get_anthropic_client()
        msg = _anthropic_client.messages.create(
            model=_cfg.llm_model,
            max_tokens=_cfg.llm_max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return msg.content[0].text

    if _openai_client is None:
        _openai_client = _get_openai_client()
    resp = _openai_client.chat.completions.create(
        model=_cfg.llm_model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=_cfg.llm_temp,
        max_tokens=_cfg.llm_max_tokens,
        timeout=_cfg.llm_timeout,
    )
    return resp.choices[0].message.content.strip()


def check_llm_connectivity(log) -> bool:
    """Pre-flight ping before matchmaking queue."""
    assert _cfg is not None
    try:
        raw = llm_chat('Respond with valid JSON only: {"ok": true}', "ping")
        if raw and raw.strip():
            log(f"LLM CHECK OK | provider:{_cfg.llm_provider} model:{_cfg.llm_model}")
            return True
        log(f"LLM CHECK WARNING — empty response from {_cfg.llm_base_url} ({_cfg.llm_model})")
        return False
    except Exception as exc:
        log(f"LLM UNREACHABLE — {exc}")
        log(f"Provider:{_cfg.llm_provider} Base:{_cfg.llm_base_url} Model:{_cfg.llm_model}")
        return False


def strip_markdown_fence(raw: str) -> str:
    raw = raw.strip()
    if "```" in raw:
        match = re.search(r"```(?:json)?\s*([\s\S]*?)(?:```|$)", raw, re.I)
        if match:
            return match.group(1).strip()
    return raw


def parse_llm_json(
    raw: str,
    *,
    action_keys: tuple[str, ...],
    regex_fallback: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """
    Extract JSON object from LLM output.
    action_keys: at least one must be present (e.g. relative_angle, direction).
    regex_fallback: optional {field: regex_pattern} for partial recovery.
    """
    raw = strip_markdown_fence(raw)
    candidates = [raw]
    brace = raw.find("{")
    if brace > 0:
        candidates.append(raw[brace:])

    for chunk in candidates:
        try:
            data = json.loads(chunk)
            if not isinstance(data, dict):
                continue
            nested = data.get("action")
            if isinstance(nested, dict):
                data = {**data, **nested}
            if any(k in data for k in action_keys):
                return data
        except json.JSONDecodeError:
            pass

    if regex_fallback:
        out: dict[str, Any] = {}
        for field, pattern in regex_fallback.items():
            match = re.search(pattern, raw)
            if match:
                val = match.group(1)
                out[field] = float(val) if field in ("relative_angle", "angle", "power", "rotation", "column") else val
        if any(k in out for k in action_keys):
            for key in ("analysis", "correction", "thoughts"):
                match = re.search(rf'"{key}"\s*:\s*"([^"]*)"', raw)
                if match:
                    out[key] = match.group(1)
            return out
    return None


def trim_thoughts(text: str, max_words: int = 5) -> str:
    words = str(text).split()
    return " ".join(words[:max_words]) if words else ""
