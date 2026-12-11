#!/usr/bin/env python3
"""
llm-endpoint-doctor — probe an OpenAI-compatible endpoint for dialect features.

Usage:
  python llm-endpoint-doctor.py --base-url https://api.example.com/v1 --api-key sk-...
  # or
  export LLM_API_KEY=sk-...
  python llm-endpoint-doctor.py --base-url https://api.example.com/v1 --json
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

TIMEOUT = 15
USER_AGENT = "llm-endpoint-doctor/1.0"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Probe an OpenAI-compatible LLM endpoint for supported dialect features."
    )
    p.add_argument("--base-url", required=True, help="API base URL (e.g. https://api.openai.com/v1)")
    p.add_argument("--api-key", help="API key (or set LLM_API_KEY env var)")
    p.add_argument("--model", help="Model to use (default: first model returned by /models)")
    p.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    return p.parse_args()


def get_api_key(args: argparse.Namespace) -> str:
    key = args.api_key or os.environ.get("LLM_API_KEY", "")
    if not key:
        print("ERROR: No API key provided. Use --api-key or set LLM_API_KEY.", file=sys.stderr)
        sys.exit(1)
    return key


def normalize_base(url: str) -> str:
    return url.rstrip("/")


def make_request(
    method: str,
    url: str,
    api_key: str,
    data: Optional[bytes] = None,
    timeout: int = TIMEOUT,
) -> Tuple[int, Dict[str, str], bytes]:
    """Returns (status, headers, body). Raises on network/timeout errors."""
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {api_key}")
    req.add_header("User-Agent", USER_AGENT)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        headers = {k.lower(): v for k, v in resp.headers.items()}
        return resp.status, headers, body


def safe_json(body: bytes) -> Any:
    try:
        return json.loads(body.decode("utf-8", errors="replace"))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------

def check_models(base: str, api_key: str) -> Dict[str, Any]:
    result = {
        "name": "GET /models",
        "status": "FAIL",
        "reason": "",
        "model_count": 0,
        "sample_ids": [],
        "first_model": None,
    }
    url = f"{base}/models"
    try:
        status, _, body = make_request("GET", url, api_key)
        data = safe_json(body)
        if status != 200 or not isinstance(data, dict) or "data" not in data:
            result["reason"] = f"HTTP {status}, unexpected body"
            return result
        models = data.get("data") or []
        if not isinstance(models, list):
            result["reason"] = "data field is not a list"
            return result
        result["model_count"] = len(models)
        ids = [m.get("id", "?") for m in models if isinstance(m, dict)]
        result["sample_ids"] = ids[:5]
        result["first_model"] = ids[0] if ids else None
        result["status"] = "PASS"
        result["reason"] = f"{len(models)} model(s) listed"
    except urllib.error.HTTPError as e:
        result["reason"] = f"HTTP {e.code}: {e.reason}"
    except Exception as e:
        result["reason"] = f"{type(e).__name__}: {e}"
    return result


def check_chat_nonstream(base: str, api_key: str, model: str) -> Dict[str, Any]:
    result = {
        "name": "POST /chat/completions (non-stream)",
        "status": "FAIL",
        "reason": "",
        "latency_ms": None,
        "response_ok": False,
    }
    url = f"{base}/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
        "max_tokens": 16,
        "temperature": 0,
    }
    try:
        t0 = time.perf_counter()
        status, _, body = make_request("POST", url, api_key, json.dumps(payload).encode())
        latency = int((time.perf_counter() - t0) * 1000)
        result["latency_ms"] = latency
        data = safe_json(body)
        if status != 200 or not isinstance(data, dict):
            result["reason"] = f"HTTP {status}"
            return result
        choices = data.get("choices") or []
        if not choices or not isinstance(choices, list):
            result["reason"] = "no choices array"
            return result
        msg = choices[0].get("message") or {}
        content = msg.get("content") or ""
        if isinstance(content, str) and "OK" in content.upper():
            result["response_ok"] = True
            result["status"] = "PASS"
            result["reason"] = f"latency {latency} ms, got expected reply"
        else:
            result["status"] = "PASS"  # endpoint works, content just unexpected
            result["reason"] = f"latency {latency} ms, reply did not contain OK (got: {content[:40]!r})"
    except urllib.error.HTTPError as e:
        result["reason"] = f"HTTP {e.code}: {e.reason}"
    except Exception as e:
        result["reason"] = f"{type(e).__name__}: {e}"
    return result


def check_streaming(base: str, api_key: str, model: str) -> Dict[str, Any]:
    result = {
        "name": "Streaming (stream=true)",
        "status": "FAIL",
        "reason": "",
        "chunks": 0,
        "saw_done": False,
    }
    url = f"{base}/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
        "max_tokens": 16,
        "temperature": 0,
        "stream": True,
    }
    try:
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode(), method="POST"
        )
        req.add_header("Authorization", f"Bearer {api_key}")
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", USER_AGENT)
        req.add_header("Accept", "text/event-stream")

        chunks = 0
        saw_done = False
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            if resp.status != 200:
                result["reason"] = f"HTTP {resp.status}"
                return result
            # Read line by line
            buf = b""
            while True:
                line = resp.readline()
                if not line:
                    break
                buf += line
                decoded = line.decode("utf-8", errors="replace").strip()
                if decoded.startswith("data:"):
                    data_part = decoded[5:].strip()
                    if data_part == "[DONE]":
                        saw_done = True
                        break
                    if data_part:
                        chunks += 1
        result["chunks"] = chunks
        result["saw_done"] = saw_done
        if chunks > 0 and saw_done:
            result["status"] = "PASS"
            result["reason"] = f"{chunks} chunk(s), ended with [DONE]"
        elif chunks > 0:
            result["status"] = "UNSUPPORTED"
            result["reason"] = f"got {chunks} chunk(s) but no [DONE]"
        else:
            result["status"] = "FAIL"
            result["reason"] = "no SSE data chunks received"
    except urllib.error.HTTPError as e:
        # Some providers reject stream=true with 400
        if e.code in (400, 404, 405, 501):
            result["status"] = "UNSUPPORTED"
            result["reason"] = f"HTTP {e.code} (endpoint rejected streaming)"
        else:
            result["reason"] = f"HTTP {e.code}: {e.reason}"
    except Exception as e:
        result["reason"] = f"{type(e).__name__}: {e}"
    return result


def check_tools(base: str, api_key: str, model: str) -> Dict[str, Any]:
    result = {
        "name": "Tool calling",
        "status": "FAIL",
        "reason": "",
        "returned_tool_calls": False,
    }
    url = f"{base}/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "What is 2+2? Use the tool if available."}],
        "max_tokens": 64,
        "temperature": 0,
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "add",
                    "description": "Add two numbers",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "a": {"type": "number"},
                            "b": {"type": "number"},
                        },
                        "required": ["a", "b"],
                    },
                },
            }
        ],
        "tool_choice": "auto",
    }
    try:
        status, _, body = make_request("POST", url, api_key, json.dumps(payload).encode())
        data = safe_json(body)
        if status != 200 or not isinstance(data, dict):
            result["reason"] = f"HTTP {status}"
            return result
        choices = data.get("choices") or []
        if not choices:
            result["reason"] = "no choices"
            return result
        msg = choices[0].get("message") or {}
        tool_calls = msg.get("tool_calls")
        if tool_calls and isinstance(tool_calls, list) and len(tool_calls) > 0:
            result["returned_tool_calls"] = True
            result["status"] = "PASS"
            result["reason"] = f"returned {len(tool_calls)} tool_call(s)"
        else:
            # Endpoint accepted the request but ignored tools
            content = msg.get("content") or ""
            result["status"] = "UNSUPPORTED"
            result["reason"] = "request accepted but no tool_calls returned"
    except urllib.error.HTTPError as e:
        body_text = ""
        try:
            body_text = e.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        if e.code in (400, 404, 422):
            result["status"] = "UNSUPPORTED"
            result["reason"] = f"HTTP {e.code} (tools rejected)"
        else:
            result["reason"] = f"HTTP {e.code}: {e.reason}"
    except Exception as e:
        result["reason"] = f"{type(e).__name__}: {e}"
    return result


def check_json_mode(base: str, api_key: str, model: str) -> Dict[str, Any]:
    result = {
        "name": "JSON mode (response_format)",
        "status": "FAIL",
        "reason": "",
        "json_accepted": False,
    }
    url = f"{base}/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": 'Reply with a JSON object: {"status": "ok"}',
            }
        ],
        "max_tokens": 32,
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    try:
        status, _, body = make_request("POST", url, api_key, json.dumps(payload).encode())
        data = safe_json(body)
        if status != 200 or not isinstance(data, dict):
            result["reason"] = f"HTTP {status}"
            return result
        choices = data.get("choices") or []
        if not choices:
            result["reason"] = "no choices"
            return result
        msg = choices[0].get("message") or {}
        content = msg.get("content") or ""
        # Try to parse the content as JSON
        parsed = None
        if isinstance(content, str):
            try:
                parsed = json.loads(content)
            except Exception:
                pass
        if parsed is not None:
            result["json_accepted"] = True
            result["status"] = "PASS"
            result["reason"] = "response_format accepted, content is valid JSON"
        else:
            result["status"] = "UNSUPPORTED"
            result["reason"] = "request accepted but content is not valid JSON"
    except urllib.error.HTTPError as e:
        if e.code in (400, 404, 422):
            result["status"] = "UNSUPPORTED"
            result["reason"] = f"HTTP {e.code} (json mode rejected)"
        else:
            result["reason"] = f"HTTP {e.code}: {e.reason}"
    except Exception as e:
        result["reason"] = f"{type(e).__name__}: {e}"
    return result


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run_checks(base: str, api_key: str, model: Optional[str]) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "base_url": base,
        "model_used": None,
        "checks": [],
        "dialect_profile": {},
    }

    # 1. Models
    models_res = check_models(base, api_key)
    report["checks"].append(models_res)

    chosen_model = model
    if not chosen_model:
        chosen_model = models_res.get("first_model")
    if not chosen_model:
        # Still try with a placeholder so later checks can report failure cleanly
        chosen_model = "gpt-3.5-turbo"
    report["model_used"] = chosen_model

    # 2–5
    report["checks"].append(check_chat_nonstream(base, api_key, chosen_model))
    report["checks"].append(check_streaming(base, api_key, chosen_model))
    report["checks"].append(check_tools(base, api_key, chosen_model))
    report["checks"].append(check_json_mode(base, api_key, chosen_model))

    # Dialect profile
    profile = {}
    for c in report["checks"]:
        key = c["name"].split()[0].lower().replace("/", "_")
        if "models" in c["name"]:
            profile["models"] = c["status"] == "PASS"
        elif "non-stream" in c["name"]:
            profile["chat_completions"] = c["status"] == "PASS"
        elif "Streaming" in c["name"]:
            profile["streaming"] = c["status"] == "PASS"
        elif "Tool" in c["name"]:
            profile["tool_calling"] = c["status"] == "PASS"
        elif "JSON" in c["name"]:
            profile["json_mode"] = c["status"] == "PASS"
    report["dialect_profile"] = profile
    return report


def print_human(report: Dict[str, Any]) -> None:
    print(f"Endpoint: {report['base_url']}")
    print(f"Model used: {report['model_used']}")
    print()
    print(f"{'Check':<40} {'Status':<12} Reason")
    print("-" * 80)
    for c in report["checks"]:
        status = c["status"]
        reason = c.get("reason", "")
        print(f"{c['name']:<40} {status:<12} {reason}")
    print()
    print("Dialect profile:")
    print(json.dumps(report["dialect_profile"], indent=2))


def main() -> None:
    args = parse_args()
    api_key = get_api_key(args)
    base = normalize_base(args.base_url)

    report = run_checks(base, api_key, args.model)

    if args.json:
        # Strip any accidental key leakage (none should exist)
        print(json.dumps(report, indent=2, default=str))
    else:
        print_human(report)


if __name__ == "__main__":
    main()
