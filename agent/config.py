import json
import os

CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "model_config.json")

DEFAULT_CONFIG = {
    "provider": "ollama",
    "models": {
        "ollama": os.environ.get("OLLAMA_MODEL", "qwen3.5:9b"),
        "openai": os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
        "openrouter": os.environ.get("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
    },
    "api_keys": {
        "openai": "",
        "openrouter": "",
    },
}

PROVIDERS = {"ollama", "openai", "openrouter"}


def _merge(base, override):
    merged = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config():
    config = _merge(DEFAULT_CONFIG, {})
    if not os.path.exists(CONFIG_PATH):
        return config
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            stored = json.load(handle)
        config = _merge(config, stored)
    except Exception:
        pass
    if config.get("provider") not in PROVIDERS:
        config["provider"] = "ollama"
    return config


def save_config(config):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    cleaned = _merge(DEFAULT_CONFIG, config)
    if cleaned.get("provider") not in PROVIDERS:
        cleaned["provider"] = "ollama"
    temp_path = CONFIG_PATH + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as handle:
        json.dump(cleaned, handle, indent=2)
    os.chmod(temp_path, 0o600)
    os.replace(temp_path, CONFIG_PATH)
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except Exception:
        pass
    return cleaned


def mask_secret(value):
    if not value:
        return ""
    if len(value) <= 8:
        return "••••"
    return value[:4] + "••••" + value[-4:]


def public_config(config=None):
    config = config or load_config()
    return {
        "provider": config.get("provider", "ollama"),
        "models": dict(config.get("models") or {}),
        "credentials": {
            "openai": {
                "configured": bool((config.get("api_keys") or {}).get("openai")),
                "masked": mask_secret((config.get("api_keys") or {}).get("openai")),
            },
            "openrouter": {
                "configured": bool((config.get("api_keys") or {}).get("openrouter")),
                "masked": mask_secret((config.get("api_keys") or {}).get("openrouter")),
            },
        },
    }


def update_config(update):
    config = load_config()
    provider = update.get("provider")
    if provider in PROVIDERS:
        config["provider"] = provider
    models = config.setdefault("models", {})
    for key in ("ollama", "openai", "openrouter"):
        value = update.get(key + "_model")
        if value is not None and str(value).strip():
            models[key] = str(value).strip()
    api_keys = config.setdefault("api_keys", {})
    for key in ("openai", "openrouter"):
        value = update.get(key + "_api_key")
        if value:
            api_keys[key] = str(value).strip()
        if update.get("clear_" + key + "_key"):
            api_keys[key] = ""
    return save_config(config)
