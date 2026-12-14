# Environment Variables & External Credentials Reference

All local SQLite, security, RAG (local folder/Obsidian/upload/paste), workflow, scheduler, and local WAV speech features operate with zero external credentials. Configure optional variables below when connecting external providers:

## Core Runtime & Server
| Variable | Purpose | Default |
|---|---|---|
| `JARVIS_HOME` | Root directory for SQLite DBs, `jarvis.toml`, attachments & logs | `~/.jarvis` |
| `JARVIS_CONFIG` | Explicit path override for `jarvis.toml` | `$JARVIS_HOME/jarvis.toml` |
| `JARVIS_HOST` | HTTP/WS server bind address | `127.0.0.1` |
| `JARVIS_PORT` | HTTP/WS server bind port | `8000` |
| `JARVIS_API_KEY` | Required when binding non-loopback host (`jvs_sk_...`) | `""` |
| `JARVIS_CORS_ORIGINS` | Comma-separated allowed CORS origins (wildcard with auth disallowed) | localhost + tauri origins |
| `JARVIS_DEFAULT_ENGINE` | Default inference engine (`ollama`, `vllm`, `cloud`, etc.) | `ollama` |
| `JARVIS_DEFAULT_MODEL` | Default model ID | `qwen3.5:2b` |
| `JARVIS_NUM_CTX` | Default context window tokens for local engines | `16384` |
| `OLLAMA_HOST` | Ollama API base URL | `http://127.0.0.1:11434` |

## Cloud LLM Providers (or `jarvis auth set-cloud <provider> <key>`)
| Variable | Provider |
|---|---|
| `OPENAI_API_KEY` | OpenAI & OpenAI Whisper STT / OpenAI TTS |
| `ANTHROPIC_API_KEY` | Anthropic Claude Messages API |
| `GEMINI_API_KEY` / `GOOGLE_API_KEY` | Google Gemini API |
| `OPENROUTER_API_KEY` | OpenRouter gateway |
| `DEEPSEEK_API_KEY` | DeepSeek API |
| `MINIMAX_API_KEY` | MiniMax API |
| `NIM_API_KEY` | NVIDIA NIM endpoints |

## Speech, Web Search & Messaging Webhooks
| Variable | Feature |
|---|---|
| `DEEPGRAM_API_KEY` | Deepgram Speech-to-Text |
| `CARTESIA_API_KEY` | Cartesia Text-to-Speech (or vault tool credential `text_to_speech`) |
| `ELEVENLABS_API_KEY` | ElevenLabs Text-to-Speech |
| `TAVILY_API_KEY` / `YOUDOTCOM_API_KEY` / `SERPLY_API_KEY` / `FIRECRAWL_API_KEY` | Web search / scrape tools |
| `OPENWEATHERMAP_API_KEY` | Extended weather forecast tool |
| `GITHUB_TOKEN` | Authenticated GitHub API sync (avoids low unauthenticated rate limits) |
| `TELEGRAM_BOT_TOKEN`, `DISCORD_BOT_TOKEN`, `SLACK_BOT_TOKEN` | Outbound bot adapters (`Slack` user connector search requires `xoxp-` user token) |
| `JARVIS_WEBHOOK_SECRET` / `JARVIS_WEBHOOK_SECRET_<CHANNEL>` | HMAC-SHA256 signature verification secret for `/webhooks/{channel}` |

## Opt-In Remote Analytics (Disabled by Default)
Remote telemetry submission (`[analytics].enabled = false` by default) is strictly opt-in and sends only allowlisted non-PII hardware/benchmark scalars.
| Variable / Config | Purpose |
|---|---|
| `[analytics].host` / `[analytics].key` | Optional self-hosted or PostHog ingestion endpoint |
