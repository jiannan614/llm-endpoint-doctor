# llm-endpoint-doctor

Probe any OpenAI-compatible endpoint and see which "dialect" features it
actually supports — model listing, streaming, tool calling, JSON mode —
before you wire it into your BYOK client.

> **Built with Grok** — directed in Grok chat mode, iterated over several
> rounds, human-reviewed and tested against mock endpoints. The full
> prompt log lives in [PROMPTS.md](PROMPTS.md).

## Why

"OpenAI-compatible" is a spectrum. One provider streams clean SSE and
honors `tools`; the next accepts the same request and silently ignores
half of it. If you build or use a bring-your-own-key chat client, you
find out the hard way — mid-conversation.

`llm-endpoint-doctor` runs five small, safe probes against an endpoint
and reports `PASS` / `FAIL` / `UNSUPPORTED` for each, plus a compact
**dialect profile** you can compare across providers.

## Checks

| Check | What it verifies |
|---|---|
| `GET /models` | Endpoint reachable, model list shape, first model id |
| `POST /chat/completions` (non-stream) | Basic chat round-trip and latency |
| Streaming (`stream=true`) | SSE chunks arrive and end with `[DONE]` |
| Tool calling | `tools` accepted *and* `tool_calls` actually returned |
| JSON mode (`response_format`) | `json_object` accepted *and* content is valid JSON |

A failed check never aborts the run — it is recorded with a one-line
reason and the remaining checks continue. Every request has a 15 s
timeout, and the API key is never printed.

## Usage

Standard library only — no `pip install` needed. Python 3.8+.

```bash
export LLM_API_KEY=sk-your-key-here
python3 llm-endpoint-doctor.py --base-url https://api.openai.com/v1
```

Options:

- `--base-url` (required): API base URL, e.g. `https://api.openai.com/v1`
- `--api-key`: API key (or set the `LLM_API_KEY` environment variable)
- `--model`: model to probe (default: first model returned by `/models`)
- `--json`: machine-readable JSON report

## Example output

Against an endpoint that does not support tool calling or JSON mode:

```
Endpoint: https://api.example.com/v1
Model used: example-model-1

Check                                    Status       Reason
--------------------------------------------------------------------------------
GET /models                              PASS         2 model(s) listed
POST /chat/completions (non-stream)      PASS         latency 412 ms, got expected reply
Streaming (stream=true)                  PASS         2 chunk(s), ended with [DONE]
Tool calling                             UNSUPPORTED  HTTP 400 (tools rejected)
JSON mode (response_format)              UNSUPPORTED  HTTP 400 (json mode rejected)

Dialect profile:
{
  "models": true,
  "chat_completions": true,
  "streaming": true,
  "tool_calling": false,
  "json_mode": false
}
```

## Related

- [Jnna-Chat](https://github.com/jiannan614/Jnna-Chat) — a cloud-first
  BYOK LLM chat client for Android, where per-provider dialect
  adaptation is a daily concern. This tool is that experience, distilled.

## License

MIT — see [LICENSE](LICENSE).
