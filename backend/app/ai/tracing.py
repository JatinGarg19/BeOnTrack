"""Tracing for every model call.

Two sinks:
- The app log (backend/logs/ai_calls.jsonl) keeps metadata only: flow, provider, model, latency, tokens,
  stop reason, outcome and a hash of the system prompt. Prompts and outputs are HR data, so they are not logged.
  Set AI_TRACE=off to turn it off, or AI_TRACE_FILE to move it.
- The eval harness opens a capture() block and receives the full call (system prompt, input, raw output) for
  synthetic test cases, so a failed case can be traced back to the exact model call.
"""
import contextlib
import contextvars
import hashlib
import json
import os
import threading
import time
from datetime import datetime, timezone

from .provider import ModelRefused, ModelUnavailable

_capture: contextvars.ContextVar[list | None] = contextvars.ContextVar("ai_trace_capture", default=None)
_lock = threading.Lock()
_DEFAULT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "ai_calls.jsonl")


def prompt_version(system: str) -> str:
    """Short hash of a system prompt, so a trace shows which prompt version produced it."""
    return hashlib.sha256(system.encode("utf-8")).hexdigest()[:12]


@contextlib.contextmanager
def capture():
    """Collects full call records made in this thread (or context) while the block runs."""
    calls: list = []
    token = _capture.set(calls)
    try:
        yield calls
    finally:
        _capture.reset(token)


def _write_app_log(record: dict) -> None:
    if os.environ.get("AI_TRACE", "on").lower() in {"off", "0", "false"}:
        return
    path = os.environ.get("AI_TRACE_FILE", _DEFAULT_FILE)
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with _lock, open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
    except OSError:
        pass  # tracing must never break the feature


class Traced:
    """Wraps a provider; same interface. Records one trace per complete_json call."""

    def __init__(self, inner, flow: str):
        self.inner = inner
        self.flow = flow
        self.name = getattr(inner, "name", "unknown")

    def complete_json(self, system: str, user: str, schema: dict, context: dict | None = None) -> dict:
        if hasattr(self.inner, "last_call"):
            self.inner.last_call = {}
        started = time.perf_counter()
        outcome, output, error = "ok", None, None
        try:
            output = self.inner.complete_json(system, user, schema, context)
            return output
        except ModelUnavailable as e:
            outcome, error = "unavailable", str(e)
            raise
        except ModelRefused as e:
            outcome, error = "refused", str(e)
            raise
        except ValueError as e:  # includes json.JSONDecodeError
            outcome, error = "invalid_output", f"{type(e).__name__}: {e}"
            raise
        finally:
            meta = dict(getattr(self.inner, "last_call", None) or {})
            record = {
                "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "flow": self.flow,
                "provider": self.name,
                "prompt_version": prompt_version(system),
                "latency_s": round(time.perf_counter() - started, 3),
                "outcome": outcome,
                "error": error,
                **{k: meta.get(k) for k in ("model", "stop_reason", "usage", "request_id", "fallback_used")},
            }
            _write_app_log(record)
            calls = _capture.get()
            if calls is not None:
                calls.append({**record, "system": system, "user": user, "output": output,
                              "raw_text": meta.get("raw_text")})


def traced(provider, flow: str):
    return provider if isinstance(provider, Traced) else Traced(provider, flow)
