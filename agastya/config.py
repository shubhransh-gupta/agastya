from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_CONFIG_DIR = Path.home() / ".agastya"
DEFAULT_CONFIG_PATH = DEFAULT_CONFIG_DIR / "config.json"

PROVIDER_DEFAULTS: Dict[str, Dict[str, str]] = {
    "gemini": {
        "model": "gemini-3.5-flash-lite",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "env_key": "GEMINI_API_KEY",
    },
    "openai": {
        "model": "gpt-4o",
        "base_url": "https://api.openai.com/v1",
        "env_key": "OPENAI_API_KEY",
    },
    "anthropic": {
        "model": "claude-sonnet-4-20250514",
        "base_url": "https://api.anthropic.com/v1",
        "env_key": "ANTHROPIC_API_KEY",
    },
    "openrouter": {
        "model": "google/gemini-3.5-flash-lite",
        "base_url": "https://openrouter.ai/api/v1",
        "env_key": "OPENROUTER_API_KEY",
    },
    "deepseek": {
        "model": "deepseek-chat",
        "base_url": "https://api.deepseek.com/v1",
        "env_key": "DEEPSEEK_API_KEY",
    },
    "ollama": {
        "model": "qwen2.5vl:7b",
        "base_url": "http://127.0.0.1:11434/v1",
        "env_key": "",
    },
    "lmstudio": {
        "model": "local-model",
        "base_url": "http://127.0.0.1:1234/v1",
        "env_key": "",
    },
    "demo": {
        "model": "agastya-scripted-demo",
        "base_url": "local://demo",
        "env_key": "",
    },
}


@dataclass
class AgastyaConfig:
    """Runtime configuration for Agastya."""

    provider: str = "gemini"
    model: str = ""
    decider_model: str = ""
    api_key: str = ""
    base_url: str = ""
    ws_host: str = "127.0.0.1"
    ws_port: int = 8765
    max_steps: int = 20
    step_delay: float = 0.15
    require_confirmation: bool = True
    extra: Dict[str, Any] = field(default_factory=dict)

    def resolved_model(self) -> str:
        if self.model:
            return self.model
        return PROVIDER_DEFAULTS.get(self.provider, {}).get("model", "gpt-4o")

    def resolved_base_url(self) -> str:
        if self.base_url:
            return self.base_url.rstrip("/")
        if self.provider == "ollama":
            return os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/") + "/v1"
        return PROVIDER_DEFAULTS.get(self.provider, {}).get("base_url", "").rstrip("/")

    def resolved_api_key(self) -> str:
        if self.api_key:
            return self.api_key
        env_key = PROVIDER_DEFAULTS.get(self.provider, {}).get("env_key", "")
        if env_key:
            val = os.environ.get(env_key, "")
            if val:
                return val
        if self.provider == "gemini":
            return os.environ.get("GOOGLE_API_KEY", "")
        return ""

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "AgastyaConfig":
        cfg_path = path or DEFAULT_CONFIG_PATH
        data: Dict[str, Any] = {}
        if cfg_path.exists():
            try:
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
            except Exception:
                data = {}

        provider = os.environ.get("AGASTYA_PROVIDER") or data.get("provider") or "gemini"
        return cls(
            provider=provider.lower(),
            model=os.environ.get("AGASTYA_MODEL") or data.get("model") or "",
            decider_model=os.environ.get("AGASTYA_DECIDER_MODEL") or data.get("decider_model") or "",
            api_key=os.environ.get("AGASTYA_API_KEY") or data.get("api_key") or "",
            base_url=os.environ.get("AGASTYA_BASE_URL") or data.get("base_url") or "",
            ws_host=os.environ.get("AGASTYA_WS_HOST") or data.get("ws_host") or "127.0.0.1",
            ws_port=int(os.environ.get("AGASTYA_WS_PORT") or data.get("ws_port") or 8765),
            max_steps=int(os.environ.get("AGASTYA_MAX_STEPS") or data.get("max_steps") or 20),
            step_delay=float(os.environ.get("AGASTYA_STEP_DELAY") or data.get("step_delay") or 0.15),
            require_confirmation=bool(data.get("require_confirmation", True)),
            extra=data.get("extra") or {},
        )

    def save(self, path: Optional[Path] = None) -> Path:
        cfg_path = path or DEFAULT_CONFIG_PATH
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "provider": self.provider,
            "model": self.model,
            "decider_model": self.decider_model,
            "api_key": self.api_key,
            "base_url": self.base_url,
            "ws_host": self.ws_host,
            "ws_port": self.ws_port,
            "max_steps": self.max_steps,
            "step_delay": self.step_delay,
            "require_confirmation": self.require_confirmation,
            "extra": self.extra,
        }
        cfg_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return cfg_path
