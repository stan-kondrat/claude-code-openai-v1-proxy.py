# claude-code-openai-v1-proxy.py — Run Claude Code on any local or remote LLM

Use Claude Code with any OpenAI API v1 compatible LLM provider.

A lightweight proxy that translates Claude Code's Anthropic API calls into OpenAI `/v1/chat/completions` requests, letting you run Claude Code against any OpenAI API v1 compatible backend — vLLM, llama.cpp, MLX, Ollama, LM Studio, Together AI, Groq, and others. **No dependencies**. **No telemetry**.

## Features

- **Single file** — one `claude-code-openai-v1-proxy.py`, no install, no virtualenv
- **No dependencies** — Python 3 stdlib only
- **No telemetry** — your prompts stay between you and your LLM
- **Full request/response logging** — every interaction saved as Markdown files (`--log-dir`) with frontmatter metadata and human-readable message content
- **Auto model selection** — queries upstream `/v1/models` on startup, picks the first available model
- **Streaming** — full SSE streaming support, tokens forwarded as they arrive
- **System prompt support** — passes system messages as a proper `role: system` turn
- **Graceful errors** — clean Ctrl+C, port-in-use detection, client disconnect handling

## How it works

```
Claude Code  →  Anthropic API format  →  [proxy]  →  OpenAI API v1 format  →  vLLM / MLX / Ollama
```

- Receives `POST /v1/messages` (Anthropic format) from Claude Code
- Translates to `POST /v1/chat/completions` (OpenAI format) and forwards to upstream
- Converts the response back to Anthropic format (including streaming)
- On startup, auto-selects the first available model from upstream `GET /v1/models`

## Usage

```bash
python3 claude-code-openai-v1-proxy.py --host HOST --port PORT --upstream URL [--model MODEL] [--log-dir DIR]
```

| Argument | Required | Description |
|---|---|---|
| `--host` | yes | Address to bind the proxy |
| `--port` | yes | Port to bind the proxy |
| `--upstream` | yes | Upstream OpenAI API v1 compatible base URL (e.g. `http://127.0.0.1:8080/v1`) |
| `--model` | no | Model to use — if omitted, auto-selected from upstream `/v1/models` |
| `--log-dir` | no | Directory to write per-request Markdown log files |

## API endpoints

| Method | Path | Description |
|---|---|---|
| `POST` | `/v1/messages` | Main inference — supports streaming (`"stream": true`) |
| `POST` | `/v1/messages/count_tokens` | Token count estimate |
| `GET` | `/v1/models` | Proxied from upstream |
| `GET` | `/v1/models/{id}` | Returns model object for any ID |
| `GET` | `/health` | Health check |

## Example

**1. Verify your upstream server is reachable:**
```bash
curl http://127.0.0.1:8080/v1/models
```

**2. Start the proxy (model auto-selected from upstream):**
```bash
python3 claude-code-openai-v1-proxy.py --host 127.0.0.1 --port 8081 --upstream http://127.0.0.1:8080/v1
```

**Or specify a model explicitly:**
```bash
python3 claude-code-openai-v1-proxy.py --host 127.0.0.1 --port 8081 --upstream http://127.0.0.1:8080/v1 --model mlx-community/Qwen3-Coder-Next-4bit
```

**3. Point Claude Code at the proxy:**
```bash
ANTHROPIC_BASE_URL=http://127.0.0.1:8081 claude -p "hi"
```

**With request logging:**
```bash
python3 claude-code-openai-v1-proxy.py --host 127.0.0.1 --port 8081 --upstream http://127.0.0.1:8080/v1 --log-dir ./logs
```

## Requirements

Python 3 standard library only — no external packages needed.

## Similar projects

| Project | Language | Notes |
|---|---|---|
| [1rgs/claude-code-proxy](https://github.com/1rgs/claude-code-proxy) | Python | Most popular; uses LiteLLM (external dep) |
| [fuergaosi233/claude-code-proxy](https://github.com/fuergaosi233/claude-code-proxy) | Python/FastAPI | External deps; big/small model mapping |
| [nielspeter/claude-code-proxy](https://github.com/nielspeter/claude-code-proxy) | Python | OpenRouter/Ollama focus; tool call support |
| [takltc/claude-code-chutes-proxy](https://github.com/takltc/claude-code-chutes-proxy) | Python | Same translation approach, Chutes backend |
| [MadAppGang/claudish](https://github.com/MadAppGang/claudish) | Node.js | CLI wrapper; starts proxy + Claude Code together |
| [BerriAI/litellm](https://github.com/BerriAI/litellm) | Python | Full AI gateway; 100+ providers; heavy |

**What makes this one different:** single Python file, zero external dependencies, no framework, and built-in Markdown request/response logging for inspecting exactly what Claude Code sends and receives.
