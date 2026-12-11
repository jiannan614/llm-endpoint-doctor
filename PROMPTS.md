# Prompt log

This tool was built by directing **Grok in chat mode**: a human wrote the
specification, Grok wrote the code, and every round was reviewed and
tested before committing. This file records the prompts as sent, so the
process is reproducible.

## Round 1 — initial implementation (2026-12-11)

Prompt sent to Grok:

```text
Build a small command-line tool in a single Python file (standard library only, no pip dependencies) called llm-endpoint-doctor.

Purpose: given an OpenAI-compatible API base URL and API key, it probes the endpoint and reports which "dialect" features it actually supports, so developers using BYOK chat clients know what will work before wiring it up.

Requirements:
- CLI args: --base-url (required), --api-key (or read from env LLM_API_KEY), --model (optional; default to first model from /models), --json for machine-readable output
- Checks to run:
  1. GET /models — reachable? how many models? list first 5 ids
  2. POST /chat/completions non-streaming ping ("Reply with OK") — latency, response shape correct?
  3. Streaming — send stream=true, verify SSE chunks arrive and end with [DONE]
  4. Tool calling — send a tools definition, check whether it returns tool_calls or errors/ignores
  5. JSON mode — send response_format json_object, check if accepted
- Each check reports PASS / FAIL / UNSUPPORTED with a one-line reason; never crash on a failed check, record the error and continue
- Final output: a clean summary table, plus a "dialect profile" JSON block summarizing capabilities
- Timeouts on every request (15s), clear error messages, no API key ever printed in output

Write the complete file, then show me an example run and example output.
```

What came back: a complete single-file implementation
(`llm-endpoint-doctor.py`, stdlib only) covering all five checks, the
three-state status model, and the dialect profile.

Human review and testing before committing:

- Read the full source; confirmed the API key is only ever sent in the
  `Authorization` header and never printed, including in error paths.
- Ran it against a full-featured local mock endpoint: all five checks
  `PASS`, default model selection worked.
- Ran it against a limited mock that rejects `tools` and
  `response_format` with HTTP 400: both correctly reported
  `UNSUPPORTED`, the rest still passed.
- Ran it against an unreachable endpoint: all five checks reported
  `FAIL` with reasons, process exited cleanly without a traceback.
- Ran it with no API key: clean error message, exit code 1.

Known nits left for a later round: a few unused variables
(`buf`, `body_text`, `content`, `key`) and an unused `List` import.
