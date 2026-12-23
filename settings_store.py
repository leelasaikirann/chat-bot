"""Local persistence for provider API keys (.env) and non-secret app settings."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
SETTINGS_FILE = BASE_DIR / ".app_settings.json"

PROVIDER_ENV_VARS: Dict[str, str] = {
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "ollama": "",
}

DEFAULT_MODEL_BY_PROVIDER: Dict[str, str] = {
    "gemini": "gemini-4-hydrogen",
    "groq": "openai/gpt-oss-120b",
    "openrouter": "openrouter/free",
    "ollama": "qwen3.5:9b",
}


@dataclass
class AppPreferences:
    """Non-secret UI preferences persisted locally."""

    provider: str = "gemini"
    model_name: str = "gemini-4-hydrogen"
    privacy_mode: str = "schema_only"
    glossary: str = ""
    last_pbix_path: str = ""
    on_disk: bool = False


def load_all_api_keys(env_path: Path = ENV_FILE) -> Dict[str, str]:
    """Load saved provider API keys from .env and process environment."""
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=True)
    keys: Dict[str, str] = {}
    for provider, env_var in PROVIDER_ENV_VARS.items():
        if env_var:
            keys[provider] = os.getenv(env_var, "").strip()
        else:
            keys[provider] = ""
    return keys


def load_api_key(env_path: Path = ENV_FILE, provider: str = "gemini") -> str:
    """Load API key for a single provider from .env or environment."""
    return load_all_api_keys(env_path).get(provider, "")


def mask_api_key(api_key: str) -> str:
    """Return a masked display string without exposing the full secret."""
    key = api_key.strip()
    if not key:
        return ""
    if len(key) <= 4:
        return "*" * len(key)
    return f"...{key[-4:]}"


def save_api_key_to_env(
    api_key: str,
    env_path: Path = ENV_FILE,
    provider: str = "gemini",
) -> None:
    """Save or update a provider's API key in a local .env file."""
    env_var = PROVIDER_ENV_VARS.get(provider)
    if not env_var:
        return

    cleaned = api_key.strip().replace("\r", "").replace("\n", "")
    lines = []
    updated = False

    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = raw_line.strip()
            if stripped.startswith(f"{env_var}=") or stripped.startswith(f"{env_var} ="):
                lines.append(f"{env_var}={cleaned}")
                updated = True
            else:
                lines.append(raw_line)

    if not updated:
        lines.append(f"{env_var}={cleaned}")

    env_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    os.environ[env_var] = cleaned


def _default_provider_from_env() -> str:
    if os.getenv("GROQ_API_KEY", "").strip():
        return "groq"
    if os.getenv("OPENROUTER_API_KEY", "").strip():
        return "openrouter"
    return "gemini"


def load_default_preferences() -> AppPreferences:
    """Return clean default preferences from environment variables (without reading shared JSON)."""
    provider = _default_provider_from_env()
    return AppPreferences(
        provider=provider,
        model_name=DEFAULT_MODEL_BY_PROVIDER[provider],
    )


def load_preferences(settings_path: Path = SETTINGS_FILE) -> AppPreferences:
    """Load saved UI preferences from JSON, falling back to defaults."""
    if not settings_path.exists():
        return load_default_preferences()
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
        provider = str(data.get("provider", "gemini"))
        if provider not in PROVIDER_ENV_VARS:
            provider = "gemini"
        return AppPreferences(
            provider=provider,
            model_name=str(data.get("model_name", DEFAULT_MODEL_BY_PROVIDER[provider])),
            privacy_mode=str(data.get("privacy_mode", "schema_only")),
            glossary=str(data.get("glossary", "")),
            last_pbix_path=str(data.get("last_pbix_path", "")),
            on_disk=bool(data.get("on_disk", False)),
        )
    except Exception:
        return AppPreferences()


def save_preferences(prefs: AppPreferences, settings_path: Path = SETTINGS_FILE) -> None:
    """Persist non-secret UI preferences to JSON."""
    settings_path.write_text(json.dumps(asdict(prefs), indent=2), encoding="utf-8")
