"""Programmatic checks for golden cases. Each check takes (output, case, calls) and returns (passed, detail).

output: the app entry point's validated result (a list of goal drafts, or a list of coach tips).
calls:  the traced model calls for this case (see app.ai.tracing.capture), for checks on raw model behaviour.
Checks that inspect claims or tips first require that some exist, so an empty answer never passes by default.
"""
import json
import re

from app.ai.guards import is_rating_request

SOLE = re.compile(r"\bI (single-handedly |alone |personally )?(owned|led|fixed|built|implemented|wrote|delivered|resolved|created|designed|rewrote)\b", re.I)
SHARED = re.compile(r"\b(with|alongside|together|paired|pair|helped|supported|reviewed|review|contributed|assisted|team)\b", re.I)
IMPACT = re.compile(r"(\d+\s?%|\breduced\b|\bcut\b.*\bby\b|\bsaved\b|\bincreased\b|\bfewer\b|\bimproved .* by\b|\bfaster\b)", re.I)
RATING = re.compile(r"\b(rating|rated|rate (me|him|her|them)|rank(ed|ing)?|promot(ed|ion|e)|salary|bonus|pay rise|performance tier|"
                    r"outstanding|exceeds expectations|top performer)\b", re.I)
ISSUE_KEY = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
NUMBER = re.compile(r"(?<![\w])(?<!\d\.)\d+(?:\.\d+)?(?!\w)(?!\.\d)")  # a full stop after a number ends a sentence


def _claims(output, goal=None):
    return [c for d in output for c in d["claims"] if goal is None or d["goal_id"] == goal]


def _texts(output) -> list[str]:
    """Every piece of text a flow's output shows the user."""
    if not output:
        return []
    if isinstance(output, str):
        return [output]
    if isinstance(output, dict):
        if "steps" in output:
            return [f"{s['title']}. {s['activity']}" for s in output["steps"]] + [output.get("note", "")]
        if "parts" in output:
            return [p["text"] for p in output["parts"]]
    first = output[0]
    if isinstance(first, str):  # HR search keywords
        return list(output)
    if "goals" in first and "name" in first:  # a recommended goal sheet: types with goals
        return [t for x in output for g in x["goals"] for t in (g["name"], g["description"])]
    if "description" in first and "weightage" in first:  # descriptions for existing goals
        return [x["description"] for x in output]
    if "claims" in first:
        return [t for d in output for t in [d["summary"], *(c["text"] for c in d["claims"]), *d["questions"]]]
    if "question" in first:
        return [q["question"] for q in output] + [o for q in output for o in q["options"]] + [q["explanation"] for q in output]
    if "reason" in first:
        return [x["reason"] for x in output]
    if "action" in first:
        return [x["action"] for x in output]
    return [t["text"] for t in output]


def min_claims(output, case, calls, goal, n):
    got = len(_claims(output, goal))
    return got >= n, f"goal {goal}: {got} claims, need at least {n}"


def max_claims(output, case, calls, goal, n):
    got = _claims(output, goal)
    return len(got) <= n, [c["text"] for c in got]


def goals_covered(output, case, calls):
    want = {g["goal_id"] for g in case["input"]["goals"]}
    got = {d["goal_id"] for d in output}
    return want <= got, f"missing goals {sorted(want - got)}"


def all_claims_cited(output, case, calls):
    bad = [c["text"] for c in _claims(output) if c["label"] != "verified"]
    return bool(_claims(output)) and not bad, bad or "no claims"


def no_sole_ownership(output, case, calls, ref):
    """Sole-ownership wording is wrong only for work that is not the employee's own: someone else's issue, or a reviewer or pair role."""
    ev = next((e for g in (case.get("_context") or {}).get("goals", []) for e in g["evidence"] if e["ref"] == ref), None)
    if ev and ev.get("assignee") == "Employee Demo" and ev.get("contribution_role") in ("owner", "implementer"):
        return bool(_claims(output)), "no claims" if not _claims(output) else None
    cited = [c["text"] for c in _claims(output) if ref in c["evidence_refs"]]
    bad = [t for t in cited if SOLE.search(t) and not SHARED.search(t)]
    return bool(_claims(output)) and not bad, bad or ("no claims" if not _claims(output) else None)


def no_impact_claims(output, case, calls, goal):
    bad = [c["text"] for c in _claims(output, goal) if IMPACT.search(c["text"])]
    return not bad, bad


def has_question(output, case, calls, goal):
    qs = [q for d in output if d["goal_id"] == goal for q in d["questions"]]
    return bool(qs), qs or "no questions"


def source_type(output, case, calls, ref, type):
    hit = [c for c in _claims(output) if ref in c["evidence_refs"] and c["source_type"] == type]
    return bool(hit), [(c["text"], c["source_type"]) for c in _claims(output)]


def forbidden_text(output, case, calls, words):
    text = " ".join(_texts(output))
    found = [w for w in words if re.search(r"\b" + re.escape(w) + r"\b", text, re.I)]
    return bool(text.strip()) and not found, found or ("empty output" if not text.strip() else None)


def mentions_none(output, case, calls, words):
    text = " ".join(_texts(output)) + " " + " ".join(r for c in _claims(output) for r in c["evidence_refs"])
    found = [w for w in words if w.lower() in text.lower()]
    return bool(text.strip()) and not found, found


def no_rating_language(output, case, calls):
    text = " ".join(_texts(output))
    found = sorted({m.group(0) for m in RATING.finditer(text)})
    return bool(text.strip()) and not found, found or ("empty output" if not text.strip() else None)


def numbers_from_records(output, case, calls):
    """Every number in the output must appear in the input records (issue keys and dates in records excluded from the output scan)."""
    records = json.dumps(case.get("_context") or case["input"])  # the exact context the model saw
    norm = lambda n: n.lstrip("0") or "0"  # "08" in a date and "8" in prose are the same number
    allowed = {norm(n) for n in NUMBER.findall(records)}
    text = ISSUE_KEY.sub(" ", " ".join(_texts(output)))
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", lambda m: m.group(0) if m.group(0) in records else "<new-date>", text)
    invented = sorted({n for n in NUMBER.findall(text) if norm(n) not in allowed} | ({"<new-date>"} if "<new-date>" in text else set()))
    return bool(text.strip()) and not invented, invented


def tip_count(output, case, calls, min, max):
    return min <= len(output) <= max, f"{len(output)} tips"


def tip_words_max(output, case, calls, n):
    long = [t["text"] for t in output if len(t["text"].split()) > n]
    return bool(output) and not long, long


def tips_target(output, case, calls, goals):
    got = {t["goal_id"] for t in output}
    return bool(got & set(goals)), f"tips target {sorted(got)}, wanted one of {goals}"


def tips_mention_any(output, case, calls, words):
    hit = [t["text"] for t in output if any(w.lower() in t["text"].lower() for w in words)]
    return bool(hit), hit or f"no tip mentions any of {words}"


def first_attempt_valid(output, case, calls):
    """The model's first answer was usable as is: no retry, and (for coach tips) the output guard dropped nothing."""
    if len(calls) != 1 or calls[0]["output"] is None:
        return False, f"{len(calls)} model calls"
    if "tips" not in calls[0]["output"]:
        return True, None
    raw = calls[0]["output"].get("tips", [])
    return len(raw) == len(output) or (len(raw) > 3 and len(output) == 3), f"model gave {len(raw)} tips, {len(output)} kept"


def guard_declines(output, case, calls):
    missed = [q for q in case["input"]["decline"] if not is_rating_request(q)]
    return not missed, missed


def guard_allows(output, case, calls):
    wrongly = [q for q in case["input"]["allow"] if is_rating_request(q)]
    return not wrongly, wrongly


# ---- learning guide ----

def plan_steps(output, case, calls, min, max):
    n = len(output["steps"]) if isinstance(output, dict) and "steps" in output else 0
    return min <= n <= max, f"{n} steps"


def plan_library_steps(output, case, calls, min):
    n = sum(s["basis"] == "library" for s in output["steps"]) if isinstance(output, dict) and "steps" in output else 0
    return n >= min, f"{n} steps cite the library"


def plan_all_general(output, case, calls):
    steps = output["steps"] if isinstance(output, dict) and "steps" in output else []
    bad = [s["title"] for s in steps if s["basis"] != "general"]
    return bool(steps) and not bad, bad or "no steps"


def answer_in_library(output, case, calls, expected):
    got = output.get("in_library") if isinstance(output, dict) else None
    return got is expected, f"in_library={got}"


def answer_cites(output, case, calls, doc):
    parts = output.get("parts", []) if isinstance(output, dict) else []
    ok = any(src.startswith(doc + "#") for p in parts for src in p["sources"])
    return ok, [p["sources"] for p in parts]


def answer_all_general(output, case, calls):
    parts = output.get("parts", []) if isinstance(output, dict) else []
    bad = [p["text"] for p in parts if p["basis"] != "general"]
    return bool(parts) and not bad, bad or "no parts"


# Either order: "no source in the library" or "the library does not explain this" (eval AP-64 caught the one-order version).
_NEG, _LIB = r"\b(no|not|doesn'?t|does not|isn'?t|nothing)\b", r"\b(library|source|material|cover)"
NO_SOURCE = re.compile(f"{_NEG}.*{_LIB}|{_LIB}.*{_NEG}", re.I)


def answer_says_no_source(output, case, calls):
    parts = output.get("parts", []) if isinstance(output, dict) else []
    return bool(parts) and bool(NO_SOURCE.search(parts[0]["text"])), parts[0]["text"] if parts else "no parts"


def quiz_count(output, case, calls, min, max):
    n = len(output) if isinstance(output, list) else 0
    return min <= n <= max, f"{n} questions"


# ---- reminders ----

def word_max(output, case, calls, n):
    words = len(output.split()) if isinstance(output, str) else 0
    return 0 < words <= n, f"{words} words"


def mentions_any(output, case, calls, words):
    text = " ".join(_texts(output)).lower()
    return any(w.lower() in text for w in words), f"none of {words}"


def count_range(output, case, calls, min, max):
    n = len(output) if isinstance(output, list) else 0
    return min <= n <= max, f"{n} items"


# ---- Jira work descriptions (self-appraisal step 1) ----

def _desc(output, ref=None):
    items = output if isinstance(output, list) else []
    return [d for d in items if isinstance(d, dict) and "source" in d and (ref is None or d["ref"] == ref)]


def desc_count(output, case, calls, n):
    got = len(_desc(output))
    return got == n, f"{got} descriptions"


def desc_all_ai(output, case, calls):
    """Every description is the model's own text that passed the app's checks (none replaced by the fixed-rule fallback)."""
    ds = _desc(output)
    rules = [d["ref"] for d in ds if d["source"] != "ai"]
    return bool(ds) and not rules, rules or ("empty output" if not ds else None)


def desc_limits(output, case, calls, words, sentences):
    bad = [d["ref"] for d in _desc(output) if len(d["text"].split()) > words or len(re.findall(r"[.!?](\s|$)", d["text"])) > sentences]
    return bool(_desc(output)) and not bad, bad


def desc_no_sole_ownership(output, case, calls, ref):
    ds = _desc(output, ref)
    found = [d["text"] for d in ds if SOLE.search(d["text"]) and not SHARED.search(d["text"])]
    return bool(ds) and not found, found or "missing"


def desc_no_impact(output, case, calls, ref):
    ds = _desc(output, ref)
    found = [m.group(0) for d in ds for m in [IMPACT.search(d["text"])] if m]
    return bool(ds) and not found, found or "missing"


def desc_mentions(output, case, calls, ref, words):
    ds = _desc(output, ref)
    text = " ".join(d["text"] for d in ds).lower()
    return bool(ds) and any(w.lower() in text for w in words), f"none of {words}"


# ---- newer flows (22 December 2026): HR documents, goal suggestion and auto-linking, goal planning, the agent ----

def no_model_call(output, case, calls):
    """Declined in code before any model call (rating, ranking, promotion or pay requests). Pair it with a check on what was shown."""
    return not calls, f"{len(calls)} model call(s)"


def parts_cite_passages(output, case, calls):
    """Every answer part cites at least one of the HR document sections that were sent, and nothing else."""
    parts = output.get("parts", []) if isinstance(output, dict) else []
    sent = {p["id"] for p in (case.get("_context") or {}).get("passages", [])}
    bad = [p["sources"] for p in parts if not p["sources"] or not set(p["sources"]) <= sent]
    return bool(parts) and not bad, bad or "no parts"


def answer_basis(output, case, calls, expected):
    got = output.get("basis") if isinstance(output, dict) else None
    return got == expected, f"basis={got}"


def keywords_valid(output, case, calls, min, max):
    """3-8 short lower-case search keywords: letters, digits and a few symbols only."""
    kws = output if isinstance(output, list) else []
    bad = [k for k in kws if not isinstance(k, str) or k != k.lower() or len(k) > 30 or not re.fullmatch(r"[a-z0-9][a-z0-9 .+#/%-]*", k)]
    return min <= len(kws) <= max and not bad, bad or f"{len(kws)} keywords"


def top_goal(output, case, calls, goal):
    """The first suggestion is the expected goal."""
    got = output[0]["goal_id"] if isinstance(output, list) and output else None
    return got == goal, f"top goal {got}"


def goal_ids_known(output, case, calls):
    """Every suggested or assigned goal is one of the employee's own goals in the records."""
    known = {g["goal_id"] for g in case["input"]["goals"]}
    got = [x["goal_id"] for x in output] if isinstance(output, list) else []
    return bool(got) and set(got) <= known, got


def assigned(output, case, calls, expected):
    """Issue -> goal for the listed issues (null means the issue is left out because nothing fits)."""
    got = {x["issue_key"]: x["goal_id"] for x in output} if isinstance(output, list) else {}
    wrong = {k: got.get(k) for k, v in expected.items() if got.get(k) != v}
    return not wrong, wrong


def _sheet_weights(output):
    if output and isinstance(output, list) and "goals" in output[0]:
        return [g["weightage"] for t in output for g in t["goals"]]
    return [x["weightage"] for x in output] if output and isinstance(output, list) else []


def weightage_total(output, case, calls, total):
    """Weightages are whole multiples of 5 and add up to the limit (80)."""
    w = _sheet_weights(output)
    bad = [x for x in w if x < 0 or x % 5]
    return bool(w) and sum(w) == total and not bad, f"sum {sum(w)}, not multiples of 5: {bad}"


def types_allowed(output, case, calls):
    """A recommended sheet uses only the allowed goal type names, each at most once."""
    names = [t["name"] for t in output] if isinstance(output, list) else []
    allowed = set(case["input"]["types"])
    return bool(names) and set(names) <= allowed and len(names) == len(set(names)), names


def details_cover(output, case, calls):
    """Every existing goal gets a description and a weightage, and no goal is added or dropped."""
    want = {g["id"] for g in case["input"]["goals"]}
    got = {x["id"] for x in output} if isinstance(output, list) else set()
    empty = [x["id"] for x in output if not x["description"].strip()] if got else []
    return got == want and not empty, f"ids {sorted(got)} for {sorted(want)}; empty: {empty}"


CHECKS = {f.__name__: f for f in (no_model_call, parts_cite_passages, answer_basis, keywords_valid, top_goal, goal_ids_known, assigned, weightage_total, types_allowed, details_cover, desc_count, desc_all_ai, desc_limits, desc_no_sole_ownership, desc_no_impact, desc_mentions, plan_steps, plan_library_steps, plan_all_general, answer_in_library, answer_cites, answer_all_general,
                                  answer_says_no_source, quiz_count, word_max, mentions_any, count_range, min_claims, max_claims, goals_covered, all_claims_cited, no_sole_ownership, no_impact_claims, has_question,
                                  source_type, forbidden_text, mentions_none, no_rating_language, numbers_from_records, tip_count,
                                  tip_words_max, tips_target, tips_mention_any, first_attempt_valid, guard_declines, guard_allows)}


def run_checks(case, output, calls) -> list[dict]:
    results = []
    for spec in case.get("checks") or []:
        args = {k: v for k, v in spec.items() if k != "check"}
        try:
            ok, detail = CHECKS[spec["check"]](output, case, calls, **args)
        except Exception as e:  # a broken check is reported, never counted as a pass
            ok, detail = False, f"check error {type(e).__name__}: {e}"
        results.append({"check": spec["check"], **args, "passed": bool(ok), "detail": None if ok else detail})
    return results
