"""Model providers, switched by MODEL_PROVIDER (claude | ollama | fake). Every provider returns schema-shaped JSON."""
import json
import sys
import os
from typing import Protocol

from ..config import settings


class ModelUnavailable(Exception):
    """The provider could not be reached; the manual workflow must keep working (eval AP-25)."""


class ModelRefused(Exception):
    """The model declined the request."""


class Provider(Protocol):
    name: str

    def complete_json(self, system: str, user: str, schema: dict, context: dict | None = None) -> dict: ...


def _user_env(name: str) -> str | None:
    """On Windows, the user-level environment variable, for a process that started before it was set (the value is read, never logged)."""
    if sys.platform != "win32" or os.environ.get("BEONTRACK_SKIP_DOTENV") == "1":  # tests never read a developer's own environment
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            value, _ = winreg.QueryValueEx(k, name)
            return value or None
    except OSError:
        return None


class ClaudeProvider:
    """Claude via the official Anthropic SDK. Credentials come from the environment (ANTHROPIC_API_KEY or `ant auth login`)."""

    name = "claude"
    last_call: dict = {}  # details of the latest call, read by app.ai.tracing

    def __init__(self):
        import anthropic

        self._anthropic = anthropic
        key = os.environ.get("ANTHROPIC_API_KEY") or _user_env("ANTHROPIC_API_KEY")
        try:
            self.client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        except anthropic.AnthropicError as e:  # no API key or `ant auth login` credentials
            raise ModelUnavailable("Claude credentials are missing. Set ANTHROPIC_API_KEY, or MODEL_PROVIDER=fake for offline use.") from e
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
        except TypeError as e:  # the SDK raises this when no credentials could be found
            raise ModelUnavailable("Claude credentials are missing. Set ANTHROPIC_API_KEY (handbook section 13).") from e
        except a.RateLimitError as e:
            raise ModelUnavailable("Claude rate limit reached; try again shortly.") from e
        except a.AuthenticationError as e:
            raise ModelUnavailable("Claude credentials are missing or invalid.") from e
        except a.APIStatusError as e:
            raise ModelUnavailable(f"Claude API error {e.status_code}.") from e
        except a.APIConnectionError as e:
            raise ModelUnavailable("Could not reach the Claude API.") from e
        except TypeError as e:
            # The SDK raises TypeError at request time when no API key or login credentials are found.
            if "authentication" in str(e).lower():
                raise ModelUnavailable("Claude credentials are missing. Set ANTHROPIC_API_KEY, or MODEL_PROVIDER=fake for offline use.") from e
            raise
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
            raise ModelUnavailable("Set OLLAMA_MODEL to a model you have pulled.")  # only if the default is overridden with an empty value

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
        props = schema.get("properties", {})
        for key, fn in (("steps", _fake_plan), ("parts", _fake_answer), ("quiz", _fake_quiz), ("message", _fake_draft),
                        ("picks", _fake_rank), ("first", _fake_summary), ("key_points", _fake_notes), ("cards", _fake_cards),
                        ("task", _fake_practice), ("suggestions", _fake_goal_suggest), ("plan_types", _fake_plan_types), ("plan_weights", _fake_plan_weights), ("assignments", _fake_goal_assign), ("criteria", _fake_feedback), ("keywords", _fake_keywords), ("next_steps", _fake_next),
                        ("descriptions", _fake_descriptions), ("answer_parts", _fake_hr_docs), ("search_terms", _fake_hr_terms),
                        ("action", _fake_agent)):
            if key in props:
                return fn(context or {})
        if "tips" in props:  # coach tips: one per goal that needs attention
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
                role = ev.get("contribution_role") or "contributor"
                text = ev.get("work_description") or f"As {role}, I worked on {ev['key']}: {ev['summary']}."
                claims.append({"text": text, "evidence_refs": [ev["ref"]]})
            if not g["evidence"]:
                questions.append(f"No evidence is linked to '{g['title']}'. What did you complete, and can you add a source?")
            else:
                questions.append(f"What impact did the work on '{g['title']}' have? Add a source if you can.")
            goals.append({"goal_id": g["goal_id"], "summary": f"Progress on {g['title']}.", "claims": claims, "questions": questions})
        return {"goals": goals}


def _first_sentence(text: str) -> str:
    return text.split(". ")[0].rstrip(".") + "."


def _fake_plan(ctx: dict) -> dict:
    ps = ctx.get("passages", [])
    if not ps:
        goal = ctx.get("request", "").removeprefix("Learning goal: ")
        return {"note": "The library has no material on this goal yet.", "steps": [
            {"week": 1, "title": "Find approved material", "activity": f"Ask your manager or team for approved material on {goal}.", "sources": []},
            {"week": 2, "title": "Try a small exercise", "activity": "Pick one small task from your own work and try what you learned.", "sources": []},
            {"week": 3, "title": "Write down what you learned", "activity": "Note what worked and what you would do next time.", "sources": []}]}
    return {"note": "", "steps": [{"week": i + 1, "title": p["section"], "activity": f"Read '{p['section']}' in {p['title']} and try it on a small example.",
                                   "sources": [p["id"]]} for i, p in enumerate(ps[:5])]}


def _fake_answer(ctx: dict) -> dict:
    ps = ctx.get("passages", [])
    if not ps:
        return {"in_library": False, "parts": [{"text": "The library has no source for this question yet.", "sources": []},
                                               {"text": "Start with the official documentation and one small practice task.", "sources": []}]}
    from ..library import tokens  # covered = every substantial question word appears in the passages found
    found = {t[:5] for p in ps for t in tokens(f"{p['title']} {p['section']} {p['text']}")}
    covered = all(t[:5] in found for t in tokens(ctx.get("request", "")) if len(t) >= 5)
    cited = [{"text": _first_sentence(p["text"]), "sources": [p["id"]]} for p in ps[:2]]
    if covered:
        return {"in_library": True, "parts": cited}
    return {"in_library": False, "parts": [{"text": "The library does not cover this question directly.", "sources": []}, *cited[:1]]}


def _fake_quiz(ctx: dict) -> dict:
    ps = ctx.get("passages", [])
    facts = [_first_sentence(p["text"]) for p in ps]
    quiz = []
    for i, p in enumerate(ps[:4]):
        wrong = [f for j, f in enumerate(facts) if j != i][:2]
        if len(wrong) < 2:
            continue
        options = wrong[:]
        options.insert(i % 3, facts[i])
        quiz.append({"question": f"Which statement comes from '{p['section']}'?", "options": options, "answer_index": i % 3,
                     "source": p["id"], "explanation": facts[i]})
    return {"quiz": quiz}


def _fake_draft(ctx: dict) -> dict:
    facts = "; ".join(ctx.get("facts", [])) or "please check your goals"
    return {"message": f"Hi {ctx.get('recipient_first_name', 'there')}, a quick reminder about {ctx.get('topic_label', 'your goals').lower()}: {facts}. Thank you!"}


def _fake_rank(ctx: dict) -> dict:
    return {"picks": [{"candidate_id": c["candidate_id"], "reason": " ".join((c["facts"] or [c["topic_label"]])[0].split()[:20])}
                      for c in ctx.get("candidates", [])[:5]]}


def _fake_goal_suggest(ctx: dict) -> dict:
    from .goal_suggest import rule_based  # lazy: goal_suggest imports this module
    return {"suggestions": rule_based(ctx.get("issue", {}), ctx.get("goals", []))}


def _fake_plan_types(ctx: dict) -> dict:
    from .goal_plan_ai import rule_based_plan  # lazy: goal_plan_ai imports this module
    return {"plan_types": rule_based_plan(ctx.get("role", "Other"), ctx.get("types", []))}


def _fake_plan_weights(ctx: dict) -> dict:
    from .goal_plan_ai import rule_based_details
    d = rule_based_details(ctx.get("role", "Other"), ctx.get("goals", []))
    return {"plan_weights": [{"id": i, "description": v["description"], "weightage": v["weightage"]} for i, v in d.items()]}


def _fake_goal_assign(ctx: dict) -> dict:
    from .goal_suggest import rule_based
    out = []
    for issue in ctx.get("issues", []):
        top = rule_based(issue, ctx.get("goals", []))[:1]
        out += [{"issue_key": issue["key"], **t} for t in top]
    return {"assignments": out}


def _fake_summary(ctx: dict) -> dict:
    groups: dict = {}
    for r in ctx.get("open_reminders", []):
        groups.setdefault(r["topic_label"], []).append(r["reminder_id"])
    return {"first": [{"reminder_ids": ids, "action": f"{label}." if len(ids) == 1 else f"{label} ({len(ids)} reminders)."}
                      for label, ids in list(groups.items())[:3]]}


def _sentences(text: str) -> list[str]:
    return [x.strip().rstrip(".") + "." for x in text.split(". ") if x.strip()]


def _fake_notes(ctx: dict) -> dict:
    ps = ctx.get("passages", [])
    if not ps:
        return {"key_points": [{"text": "The library has no material on this topic yet.", "sources": []},
                               {"text": "Start with the official documentation and one small exercise.", "sources": []}],
                "worked_example": [], "common_mistakes": [], "check_questions": ["What would you try first?"]}
    kp = [{"text": _sentences(p["text"])[0], "sources": [p["id"]]} for p in ps[:4]]
    first = ps[0]
    ex = _sentences(first["text"])[1:2] or _sentences(first["text"])[:1]
    return {"key_points": kp, "worked_example": [{"text": f"Example: {ex[0]}", "sources": [first["id"]]}],
            "common_mistakes": [{"text": f"Skipping '{p['section']}' before you start.", "sources": [p["id"]]} for p in ps[1:3]],
            "check_questions": [f"What does '{p['section']}' recommend?" for p in ps[:2]]}


def _fake_cards(ctx: dict) -> dict:
    ps = ctx.get("passages", [])
    cards = [{"front": f"What is the main idea of '{p['section']}'?", "back": _sentences(p["text"])[0], "source": p["id"]} for p in ps[:8]]
    for p in ps:
        if len(cards) >= 6:
            break
        more = _sentences(p["text"])[1:2]
        if more:
            cards.append({"front": f"In '{p['section']}', what else matters?", "back": more[0], "source": p["id"]})
    return {"cards": cards}


def _fake_practice(ctx: dict) -> dict:
    ps = ctx.get("passages", [])
    sec = ps[0]["section"] if ps else ctx.get("request", "the topic").removeprefix("Topic: ")
    return {"task": f"Apply '{sec}' to a small made-up example and write down what you did.",
            "instructions": ["Read the cited section.", "Create a small sample with made-up data.", "Apply the idea and note the result."],
            "success_criteria": ["The example follows the section's main advice.", "No real passwords, keys or customer data are used."],
            "sources": [p["id"] for p in ps[:2]]}


def _fake_feedback(ctx: dict) -> dict:
    ps, task, attempt = ctx.get("passages", []), ctx.get("task", {}), ctx.get("attempt", "")
    met = "partly" if len(attempt.split()) >= 8 else "no"
    src = [ps[0]["id"]] if ps else []
    return {"criteria": [{"criterion": c, "met": met, "note": "Covered in part; add one more concrete detail." if met == "partly"
                          else "Not covered in the attempt."} for c in task.get("success_criteria", [])],
            "strengths": [{"text": "You worked on the task with your own example.", "sources": []}] if met == "partly" else [],
            "improvements": [{"text": f"Compare your attempt with '{ps[0]['section']}' and add what is missing." if ps
                              else "Add a concrete example.", "sources": src}]}


_SYNONYMS = {"exception": ["error", "errors", "handling"], "exceptions": ["error", "errors", "handling"], "bug": ["error"],
             "crash": ["error", "exit"], "logs": ["logging"], "log": ["logging"], "secret": ["password", "environment"],
             "secrets": ["password", "environment"], "credentials": ["secrets", "password"], "query": ["jql", "search"],
             "rule": ["rules", "conditions"], "rules": ["conditions", "actions"], "script": ["automation", "scripts"],
             "version": ["git", "commit"], "retry": ["retries", "network"], "rerun": ["idempotent", "twice"]}


def _fake_keywords(ctx: dict) -> dict:
    import re as _re
    words = [w for w in _re.findall(r"[a-z0-9]+", ctx.get("request", "").lower()) if len(w) > 3]
    out = []
    for w in words:
        for k in [w, *_SYNONYMS.get(w, [])]:
            if k not in out:
                out.append(k)
    return {"keywords": out[:8] or ["learning"]}


def _fake_next(ctx: dict) -> dict:
    return {"next_steps": [{"text": f"Re-read '{w['section']}' and retake the quiz.", "sources": [w["id"]]} for w in ctx.get("weak", [])[:3]]}


def get_provider() -> Provider:
    name = settings().model_provider
    if name == "claude":
        return ClaudeProvider()
    if name == "ollama":
        return OllamaProvider()
    if name == "fake":
        return FakeProvider()
    raise RuntimeError(f"Unknown MODEL_PROVIDER: {name}")


def _fake_descriptions(ctx: dict) -> dict:
    """Work descriptions: the fixed-rule sentence, reworded slightly so the offline demo shows an "AI draft"."""
    from .work_summary import fallback
    return {"descriptions": [{"ref": i["ref"], "text": fallback(i).replace("; delivered.", ", which was delivered.")}
                             for i in ctx.get("items", [])]}


def _fake_hr_docs(ctx: dict) -> dict:
    """HR documents answer (offline stand-in): from each of the two best sections, the line that mentions the question's
    words (table rows read as "Step: value"), citing that section."""
    from ..hr_library import highlight_words
    words = highlight_words(ctx.get("question", ""))
    parts = []
    for p in ctx.get("passages", [])[:2]:
        rows, header_seen = [], False
        for line in p["text"].splitlines():
            line = line.strip()
            if not line or line.startswith("| -") or line.startswith("|-") or line.startswith("| ---"):
                continue
            if line.startswith("|"):
                if not header_seen:  # a table's first row is its header
                    header_seen = True
                    continue
                cells = [c.strip() for c in line.strip("|").split("|")]
                line = f"{cells[0]}: {', '.join(cells[1:])}" if len(cells) > 1 else cells[0]
            rows.append(line.lstrip("-0123456789. ").removeprefix("[ ] ").replace("**", "").strip())
        hit = max(rows, key=lambda r: sum(w in r.lower() for w in words), default="")  # the line matching most words
        if hit:
            parts.append({"text": hit if hit.endswith(".") else hit + ".", "sources": [p["id"]]})
    return {"in_documents": bool(parts), "answer_parts": parts or [{"text": "The HR documents do not cover this question.", "sources": []}]}


def _fake_hr_terms(ctx: dict) -> dict:
    """HR search keywords (offline stand-in): the question's longer words. The skill's meaning groups already widen
    every search in code, so the stand-in adds no knowledge of its own; the real model reads the whole skill."""
    import re as _re
    words = [w for w in _re.findall(r"[a-z0-9]+", ctx.get("question", "").lower()) if len(w) > 3]
    return {"search_terms": list(dict.fromkeys(words))[:8]}


def _fake_agent(ctx: dict) -> dict:
    """Self-appraisal agent (offline stand-in): plans, lists the goals, reads each goal's evidence, then finishes with a
    draft built from what it read, the way the single-call stand-in drafts. It follows the same steps a model would."""
    obs = ctx.get("observations", [])
    step = lambda action, tool="", goal_id=None, plan=(), draft=(): {  # noqa: E731
        "plan": list(plan), "action": action, "tool": tool, "args": {"goal_id": goal_id}, "draft": list(draft)}
    if not obs:
        return step("call_tool", "get_my_goals", plan=["List my agreed goals", "Read the Jira evidence linked to each goal",
                                                        "Draft one cited claim per piece of work", "Save the draft for me to review"])
    goals = next((o["result"]["goals"] for o in obs if o.get("tool") == "get_my_goals" and "result" in o), [])
    read = {o["result"]["goal_id"]: o["result"] for o in obs if o.get("tool") == "get_goal_evidence" and "result" in o}
    tried = {o["args"]["goal_id"] for o in obs if o.get("tool") == "get_goal_evidence"}
    todo = next((g for g in goals if g["evidence_items"] and g["goal_id"] not in tried), None)
    if todo:
        return step("call_tool", "get_goal_evidence", goal_id=todo["goal_id"])
    draft = []
    for g in goals:
        ev = read.get(g["goal_id"], {}).get("evidence", [])
        claims = [{"text": e.get("work_description") or f"As {e.get('contribution_role') or 'contributor'}, I worked on {e['key']}: {e['summary']}.",
                   "evidence_refs": [e["ref"]]} for e in ev]
        question = (f"What impact did the work on '{g['title']}' have? Add a source if you can." if ev
                    else f"No evidence is linked to '{g['title']}'. What did you complete, and can you add a source?")
        draft.append({"goal_id": g["goal_id"], "summary": f"Progress on {g['title']}.", "claims": claims, "questions": [question]})
    return step("finish", draft=draft)
