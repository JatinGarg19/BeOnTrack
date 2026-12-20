"""Model providers, switched by MODEL_PROVIDER (claude | ollama | fake). Every provider returns schema-shaped JSON."""
import json
from typing import Protocol

from ..config import settings


class ModelUnavailable(Exception):
    """The provider could not be reached; the manual workflow must keep working (eval AP-25)."""


class ModelRefused(Exception):
    """The model declined the request."""


class Provider(Protocol):
    name: str

    def complete_json(self, system: str, user: str, schema: dict, context: dict | None = None) -> dict: ...


class ClaudeProvider:
    """Claude via the official Anthropic SDK. Credentials come from the environment (ANTHROPIC_API_KEY or `ant auth login`)."""

    name = "claude"
    last_call: dict = {}  # details of the latest call, read by app.ai.tracing

    def __init__(self):
        import anthropic

        self._anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = settings().claude_model
        self.effort = settings().claude_effort

    def complete_json(self, system: str, user: str, schema: dict, context: dict | None = None) -> dict:
        a = self._anthropic
        try:
            # Server-side refusal fallback is on by default; remove `betas` and `fallbacks` to turn it off.
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
            )
        except a.RateLimitError as e:
            raise ModelUnavailable("Claude rate limit reached; try again shortly.") from e
        except a.AuthenticationError as e:
            raise ModelUnavailable("Claude credentials are missing or invalid.") from e
        except a.APIStatusError as e:
            raise ModelUnavailable(f"Claude API error {e.status_code}.") from e
        except a.APIConnectionError as e:
            raise ModelUnavailable("Could not reach the Claude API.") from e
        text = next((b.text for b in response.content if b.type == "text"), None)
        u = response.usage
        self.last_call = {
            "model": response.model, "stop_reason": response.stop_reason, "request_id": getattr(response, "_request_id", None),
            "usage": {k: getattr(u, k, None) or 0 for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")},
            "fallback_used": any(b.type == "fallback" for b in response.content), "raw_text": text,
        }
        if response.stop_reason == "refusal":
            raise ModelRefused("The model declined this request.")
        if text is None:
            raise ValueError("No text block in model response")
        return json.loads(text)


class OllamaProvider:
    """A local model through Ollama's chat API with a JSON-schema `format` (the +5 bonus path)."""

    name = "ollama"
    last_call: dict = {}

    def __init__(self):
        import httpx

        self._httpx = httpx
        self.url = settings().ollama_url.rstrip("/")
        self.model = settings().ollama_model
        if not self.model:
            raise ModelUnavailable("Set OLLAMA_MODEL to a model you have pulled.")

    def complete_json(self, system: str, user: str, schema: dict, context: dict | None = None) -> dict:
        try:
            r = self._httpx.post(
                f"{self.url}/api/chat",
                json={"model": self.model, "stream": False, "format": schema, "options": {"temperature": 0},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                timeout=180,
            )
            r.raise_for_status()
        except self._httpx.HTTPError as e:
            raise ModelUnavailable(f"Ollama error: {e}") from e
        body = r.json()
        text = body["message"]["content"]
        self.last_call = {"model": body.get("model", self.model), "stop_reason": body.get("done_reason"), "raw_text": text,
                          "usage": {"input_tokens": body.get("prompt_eval_count", 0), "output_tokens": body.get("eval_count", 0)}}
        return json.loads(text)


class FakeProvider:
    """Deterministic offline provider for development and API tests. Not used to report eval results."""

    name = "fake"
    last_call = {"model": "fake (offline)", "stop_reason": "end_turn", "usage": {"input_tokens": 0, "output_tokens": 0}}

    def complete_json(self, system: str, user: str, schema: dict, context: dict | None = None) -> dict:
        if "tips" in schema.get("properties", {}):  # coach tips: one per goal that needs attention
            tips = []
            ctx = context or {}
            goals = ctx.get("goals", [])
            if goals and ctx.get("days_left", 99) <= 7 and ctx.get("appraisal_status") in ("not_started", "draft"):
                tips.append({"goal_id": goals[0]["goal_id"], "text": f"Start your self-appraisal before the window closes in {ctx['days_left']} days."})
            for g in goals:
                if g["status"] == "at_risk":
                    tips.append({"goal_id": g["goal_id"], "text": f"Write down what is blocking '{g['title']}' and add the result you finish this week."})
                elif g["status"] != "completed" and (g["evidence_items"] == 0 or (g["days_since_evidence"] or 0) >= 14):
                    tips.append({"goal_id": g["goal_id"], "text": f"Add this week's progress on '{g['title']}' so your appraisal has recent evidence."})
            return {"tips": tips[:3] or [{"goal_id": g["goal_id"], "text": "Keep linking your work each week."} for g in (context or {}).get("goals", [])[:1]]}
        goals = []
        for g in (context or {}).get("goals", []):
            claims, questions = [], []
            for ev in g["evidence"]:
                if ev["type"] == "jira_snapshot":
                    role = ev.get("contribution_role") or "contributor"
                    claims.append({"text": f"As {role}, I worked on {ev['key']}: {ev['summary']}.", "evidence_refs": [ev["ref"]]})
                else:
                    claims.append({"text": f"{ev['evidence_type'].replace('_', ' ').capitalize()}: {ev['description']}", "evidence_refs": [ev["ref"]]})
            if not g["evidence"]:
                questions.append(f"No evidence is linked to '{g['title']}'. What did you complete, and can you add a source?")
            else:
                questions.append(f"What impact did the work on '{g['title']}' have? Add a source if you can.")
            goals.append({"goal_id": g["goal_id"], "summary": f"Progress on {g['title']}.", "claims": claims, "questions": questions})
        return {"goals": goals}


def get_provider() -> Provider:
    name = settings().model_provider
    if name == "claude":
        return ClaudeProvider()
    if name == "ollama":
        return OllamaProvider()
    if name == "fake":
        return FakeProvider()
    raise RuntimeError(f"Unknown MODEL_PROVIDER: {name}")
