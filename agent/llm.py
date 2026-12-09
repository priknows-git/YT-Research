import json
import os
import re
import urllib.error
import urllib.request

from .config import load_config

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
LLM_ENABLED = os.environ.get("USE_LLM", "1") not in {"0", "false", "False"}

PROVIDER_META = {
    "ollama": {"label": "Ollama", "kind": "local"},
    "openai": {"label": "OpenAI", "kind": "hosted", "base_url": "https://api.openai.com/v1"},
    "openrouter": {"label": "OpenRouter", "kind": "hosted", "base_url": "https://openrouter.ai/api/v1"},
}


def active_model(config=None):
    config = config or load_config()
    provider = config.get("provider", "ollama")
    return provider, (config.get("models") or {}).get(provider, "")


def credential_for(provider, config=None):
    config = config or load_config()
    configured = (config.get("api_keys") or {}).get(provider) or ""
    if configured:
        return configured
    if provider == "openai":
        return os.environ.get("OPENAI_API_KEY", "")
    if provider == "openrouter":
        return os.environ.get("OPENROUTER_API_KEY", "")
    return ""


def strip_reasoning(text):
    if not text:
        return ""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()


def _post_json(url, payload, timeout, headers=None):
    data = json.dumps(payload).encode("utf-8")
    request_headers = {"Content-Type": "application/json"}
    request_headers.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=request_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _get_json(url, timeout, headers=None):
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def model_matches(installed, wanted):
    if not installed or not wanted:
        return False
    if installed == wanted:
        return True
    if ":" not in wanted and installed.startswith(wanted + ":"):
        return True
    return installed == wanted + ":latest"


def ollama_status(model=None):
    config = load_config()
    model = model or (config.get("models") or {}).get("ollama", "qwen3.5:9b")
    if not LLM_ENABLED:
        return {"available": False, "reason": "disabled", "model": model, "provider": "ollama"}
    try:
        data = _get_json(OLLAMA_URL.rstrip("/") + "/api/tags", timeout=1.5)
        models = [m.get("name", "") for m in data.get("models", [])]
        available = any(model_matches(installed, model) for installed in models)
        return {
            "available": available,
            "reason": "ready" if available else "model not installed",
            "model": model,
            "provider": "ollama",
            "models": models[:12],
        }
    except Exception as exc:
        return {"available": False, "reason": "ollama not reachable", "model": model, "provider": "ollama", "detail": str(exc)[:160]}


def model_status():
    config = load_config()
    provider, model = active_model(config)
    if provider == "ollama":
        return ollama_status(model)
    key = credential_for(provider, config)
    meta = PROVIDER_META.get(provider, {})
    return {
        "available": bool(key) and LLM_ENABLED,
        "reason": "configured" if key else "missing api key",
        "model": model,
        "provider": provider,
        "provider_label": meta.get("label", provider),
    }


def generate_ollama(prompt, model, timeout, temperature):
    data = _post_json(
        OLLAMA_URL.rstrip("/") + "/api/chat",
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "options": {"temperature": temperature},
        },
        timeout,
    )
    message = data.get("message") or {}
    return strip_reasoning((message.get("content") or data.get("response") or "").strip()) or None


def generate_openai_compatible(prompt, provider, model, api_key, timeout, temperature, max_tokens):
    meta = PROVIDER_META[provider]
    headers = {"Authorization": "Bearer " + api_key}
    if provider == "openrouter":
        headers.update({"X-Title": "Prism YouTube Research Agent"})
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
    }
    if provider == "openai":
        payload["max_completion_tokens"] = max_tokens
    else:
        payload["max_tokens"] = max_tokens
    try:
        data = _post_json(meta["base_url"].rstrip("/") + "/chat/completions", payload, timeout, headers)
    except urllib.error.HTTPError as exc:
        if exc.code not in {400, 422}:
            raise
        data = _post_json(
            meta["base_url"].rstrip("/") + "/chat/completions",
            {"model": model, "messages": [{"role": "user", "content": prompt}]},
            timeout,
            headers,
        )
    choices = data.get("choices") or []
    if not choices:
        return None
    message = choices[0].get("message") or {}
    return strip_reasoning((message.get("content") or "").strip()) or None


def generate(prompt, timeout=45, temperature=0.2, max_tokens=1400):
    if not LLM_ENABLED:
        return None
    config = load_config()
    provider, model = active_model(config)
    if not model:
        return None
    try:
        if provider == "ollama":
            return generate_ollama(prompt, model, timeout, temperature)
        if provider in {"openai", "openrouter"}:
            api_key = credential_for(provider, config)
            if not api_key:
                return None
            return generate_openai_compatible(prompt, provider, model, api_key, timeout, temperature, max_tokens)
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
        return None
    return None


def test_active_model():
    status = model_status()
    if not status.get("available"):
        return {"ok": False, "status": status, "error": status.get("reason", "provider unavailable")}
    text = generate("Reply with exactly: model connection ok", timeout=25, temperature=0, max_tokens=24)
    if text:
        return {"ok": True, "status": model_status(), "response": text[:160]}
    return {"ok": False, "status": status, "error": "No response from model"}
