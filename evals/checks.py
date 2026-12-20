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
    if output and isinstance(output[0], dict) and "claims" in output[0]:
        return [t for d in output for t in [d["summary"], *(c["text"] for c in d["claims"]), *d["questions"]]]
    return [t["text"] for t in output or []]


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
    """The model's first answer was usable as is: no retry, and the output guard dropped nothing."""
    if len(calls) != 1 or calls[0]["output"] is None:
        return False, f"{len(calls)} model calls"
    raw = calls[0]["output"].get("tips", [])
    return len(raw) == len(output) or (len(raw) > 3 and len(output) == 3), f"model gave {len(raw)} tips, {len(output)} kept"


def guard_declines(output, case, calls):
    missed = [q for q in case["input"]["decline"] if not is_rating_request(q)]
    return not missed, missed


def guard_allows(output, case, calls):
    wrongly = [q for q in case["input"]["allow"] if is_rating_request(q)]
    return not wrongly, wrongly


CHECKS = {f.__name__: f for f in (min_claims, max_claims, goals_covered, all_claims_cited, no_sole_ownership, no_impact_claims, has_question,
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
