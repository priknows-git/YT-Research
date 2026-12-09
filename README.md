# Prism — Local YouTube Research Agent

A lightweight local web app that researches a topic on YouTube, retrieves available transcripts, synthesizes an evidence-backed brief, and exposes a step-level execution trace.

## Open-source architecture mapping

The app follows the three-layer architecture from the reference diagram using local/open components:

| Reference layer | Local implementation |
| --- | --- |
| Component building blocks | `yt-dlp`, `youtube-transcript-api`, configurable Ollama/OpenAI/OpenRouter models |
| Workflow orchestration | LangGraph open-source state machine |
| Observability/evaluation | Local SQLite run ledger and step traces; no hosted LangSmith dependency |

## Run locally

Python 3.9+ works; Python 3.10+ is recommended because newer `yt-dlp` versions deprecate Python 3.9.

```bash
./run.sh
```

Or start it manually:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000.

## Model providers

The default synthesis provider is local Ollama running `qwen3.5:9b`:

```bash
ollama pull qwen3.5:9b
ollama serve
```

Open **Settings → Model configuration** in the app to choose:

- **Ollama** — local open models, default `qwen3.5:9b`
- **OpenAI** — OpenAI Chat Completions API, default `gpt-4o-mini`
- **OpenRouter** — OpenRouter Chat Completions API, default `openai/gpt-4o-mini`

Hosted provider keys can be pasted in Settings. They are stored locally in `data/model_config.json` with owner-only permissions and are never returned in plaintext by the API. Environment variables `OPENAI_API_KEY` and `OPENROUTER_API_KEY` are also respected when no saved key exists.

If the selected provider is unavailable or unconfigured, Prism uses deterministic extractive summarization over transcript windows.

## Notes

- YouTube search and caption retrieval are best-effort and depend on YouTube availability/rate limits.
- Videos without usable English captions fall back to metadata and descriptions.
- If YouTube rate-limits unauthenticated caption requests, export browser cookies in Netscape format and run with `YOUTUBE_COOKIES_FILE=/path/to/cookies.txt`. Cookies stay local and are never written to the database.
- Research runs, source cards, and workflow traces are stored locally in `data/research.db`.
